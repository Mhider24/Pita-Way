export const CLARKSTON_LOCATION_ID = 'pw-101'

export type ForecastHour = {
  hour_start_utc: string
  hour_start_local: string
  baseline_sales_usd: number | null
  baseline_order_count: number | null
  /**
   * Toast actuals matched to this forecast hour by the backend, in the same response.
   * Absent until the backend sends them; `null` means the hour has no recorded actuals yet.
   */
  actual_sales_usd?: number | null
  actual_order_count?: number | null
  comparable_dates: string[]
  prediction_status: string
}

export type StaffingInput = {
  local_date: string
  expected_hours: number
  estimated_hours: number
  forecast_sales_usd: number | null
  forecast_order_count: number | null
  status: 'incomplete_forecast' | 'awaiting_labor_guide'
}

export type ForecastSnapshot = {
  run: {
    store_id: string
    input_kind: string
    timezone: string
    baseline_model: string
    seasonal_window_weeks: number | null
    training_cutoff_utc_exclusive: string | null
  }
  hours: ForecastHour[]
  staffing_inputs: StaffingInput[]
}

export async function loadClarkstonForecast(signal: AbortSignal): Promise<ForecastSnapshot> {
  const response = await fetch('/api/forecast/latest', { signal })
  if (response.status === 404) {
    throw new Error('Generate a forecast run and refresh this page.')
  }
  if (!response.ok) {
    throw new Error('Check that the local forecast API is running.')
  }
  const snapshot: ForecastSnapshot = await response.json()
  if (snapshot.run?.store_id !== 'clarkston' || !Array.isArray(snapshot.hours)
      || !Array.isArray(snapshot.staffing_inputs) || snapshot.staffing_inputs.length === 0) {
    throw new Error('Use the Clarkston forecast API from the integration branch.')
  }
  return snapshot
}
