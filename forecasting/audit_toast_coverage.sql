-- Run in the Azure SQL Query editor. The end date is exclusive.
-- Leave both dates NULL for the latest 28 past calendar dates in the source.
DECLARE @store_id nvarchar(100) = N'clarkston';
DECLARE @start_date date = NULL;
DECLARE @end_date date = NULL;
DECLARE @store_time_zone sysname = N'Eastern Standard Time';

IF @end_date IS NULL
BEGIN
    DECLARE @today date = CONVERT(date, SYSDATETIMEOFFSET() AT TIME ZONE @store_time_zone);

    SELECT @end_date = DATEADD(day, 1, MAX(source_date))
    FROM (
        SELECT MAX([date]) AS source_date
        FROM hourly
        WHERE store = @store_id AND [date] < @today

        UNION ALL

        SELECT MAX(business_date) AS source_date
        FROM daily_summary
        WHERE store = @store_id AND business_date < @today
    ) AS latest;
END;

IF @end_date IS NULL
    THROW 50000, 'No past Toast rows found for this store. Check the store ID and source data.', 1;

SET @start_date = COALESCE(@start_date, DATEADD(day, -28, @end_date));
IF @start_date >= @end_date
    THROW 50001, 'The start date must be earlier than the exclusive end date.', 1;

;WITH audit_dates AS (
    SELECT @start_date AS local_date
    UNION ALL
    SELECT DATEADD(day, 1, local_date)
    FROM audit_dates
    WHERE DATEADD(day, 1, local_date) < @end_date
), hour_keys AS (
    SELECT 0 AS local_hour
    UNION ALL
    SELECT local_hour + 1
    FROM hour_keys
    WHERE local_hour < 23
), source_hours AS (
    SELECT
        [date] AS local_date,
        [hour] AS local_hour,
        MIN(net_sales) AS net_sales,
        MIN(orders) AS orders,
        CASE
            WHEN COUNT_BIG(*) > 1 OR MIN(net_sales) IS NULL OR MIN(orders) IS NULL OR MIN(orders) < 0
                THEN 'invalid_or_duplicate'
            WHEN MIN(net_sales) = 0 AND MIN(orders) = 0 THEN 'explicit_zero'
            ELSE 'observed'
        END AS hour_status
    FROM hourly
    WHERE store = @store_id AND [date] >= @start_date AND [date] < @end_date
    GROUP BY [date], [hour]
), coverage AS (
    SELECT
        d.local_date,
        SUM(CASE WHEN h.hour_status = 'observed' THEN 1 ELSE 0 END) AS observed_hours,
        SUM(CASE WHEN h.hour_status = 'explicit_zero' THEN 1 ELSE 0 END) AS explicit_zero_hours,
        SUM(CASE WHEN h.hour_status = 'invalid_or_duplicate' THEN 1 ELSE 0 END) AS invalid_or_duplicate_hours,
        SUM(CASE WHEN h.hour_status IS NULL THEN 1 ELSE 0 END) AS missing_hour_keys,
        STRING_AGG(CASE WHEN h.hour_status IS NULL THEN CAST(k.local_hour AS varchar(2)) END, ',')
            WITHIN GROUP (ORDER BY k.local_hour) AS missing_local_hours,
        SUM(CASE WHEN h.hour_status IN ('observed', 'explicit_zero') THEN h.net_sales END)
            AS available_hourly_sales_before_refunds,
        SUM(CASE WHEN h.hour_status IN ('observed', 'explicit_zero') THEN CAST(h.orders AS bigint) END)
            AS available_hourly_orders
    FROM audit_dates AS d
    CROSS JOIN hour_keys AS k
    LEFT JOIN source_hours AS h ON h.local_date = d.local_date AND h.local_hour = k.local_hour
    GROUP BY d.local_date
), daily_totals AS (
    SELECT
        business_date,
        COUNT_BIG(*) AS daily_summary_rows,
        CASE WHEN COUNT_BIG(*) = 1 THEN MIN(net_sales) END AS toast_daily_sales_after_refunds,
        CASE WHEN COUNT_BIG(*) = 1 THEN MIN(orders_counted) END AS toast_daily_orders,
        CASE WHEN COUNT_BIG(*) = 1 THEN MIN(labor_hours) END AS toast_daily_labor_hours,
        CASE WHEN COUNT_BIG(*) = 1 THEN MIN(auto_clockouts) END AS toast_auto_clockouts
    FROM daily_summary
    WHERE store = @store_id AND business_date >= @start_date AND business_date < @end_date
    GROUP BY business_date
)
SELECT
    @store_id AS store_id,
    CONVERT(char(10), c.local_date, 23) AS local_date,
    c.observed_hours,
    c.explicit_zero_hours,
    c.invalid_or_duplicate_hours,
    c.missing_hour_keys,
    c.missing_local_hours,
    c.available_hourly_sales_before_refunds,
    c.available_hourly_orders,
    COALESCE(t.daily_summary_rows, 0) AS daily_summary_rows,
    t.toast_daily_sales_after_refunds,
    t.toast_daily_orders,
    t.toast_daily_labor_hours,
    t.toast_auto_clockouts
FROM coverage AS c
LEFT JOIN daily_totals AS t ON t.business_date = c.local_date
ORDER BY c.local_date
OPTION (MAXRECURSION 0);
