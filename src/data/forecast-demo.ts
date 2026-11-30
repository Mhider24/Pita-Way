import type { ForecastHour, ForecastSnapshot, StaffingInput } from './forecast-api'

/**
 * Demo-only sample payloads for the Dec 2 walkthrough.
 *
 * Each sample has the same shape as the single `/api/forecast/latest` response:
 * forecast values and the matched Toast actuals live on the same hourly row.
 * When the backend starts returning actuals, `live` mode shows them with no
 * further frontend changes, and these samples can be deleted.
 */
export type DataSource = 'live' | 'complete' | 'missing-hour'

export const DATA_SOURCES: { value: DataSource; label: string }[] = [
  { value: 'live', label: 'Live forecast API' },
  { value: 'complete', label: 'Sample: complete day' },
  { value: 'missing-hour', label: 'Sample: missing hour' },
]

const DEMO_PARAM = 'demo'

/** Reads `?demo=complete` or `?demo=missing-hour` from the URL; anything else means live. */
export function sourceFromUrl(): DataSource {
  const value = new URLSearchParams(window.location.search).get(DEMO_PARAM)
  return value === 'complete' || value === 'missing-hour' ? value : 'live'
}

/** Keeps the choice in the URL so Forecast and Schedule open on the same data. */
export function saveSourceToUrl(source: DataSource) {
  const url = new URL(window.location.href)
  if (source === 'live') url.searchParams.delete(DEMO_PARAM)
  else url.searchParams.set(DEMO_PARAM, source)
  window.history.replaceState(window.history.state, '', url)
}

/** Each sample is its own day: Tue Dec 1 is complete, Wed Dec 2 is missing one hour of actuals. */
const DEMO_DAY: Record<Exclude<DataSource, 'live'>, { date: string; dayOfMonth: number; scale: number }> = {
  complete: { date: '2026-12-01', dayOfMonth: 1, scale: 1 },
  'missing-hour': { date: '2026-12-02', dayOfMonth: 2, scale: 1.06 },
}
const UTC_OFFSET_HOURS = 5 // America/Detroit is UTC-5 in December.
/** The hour (local, 24h) with no Toast actuals in the missing-hour sample: 2:00 PM. */
export const MISSING_HOUR = 14

// 10 AM to 9 PM opening hours: [local hour, forecast sales, forecast orders, actual/forecast ratio]
const PROFILE: [number, number, number, number][] = [
  [10, 182.4, 14.2, 0.91],
  [11, 418.75, 30.6, 1.07],
  [12, 642.1, 46.8, 1.12],
  [13, 571.3, 41.5, 0.96],
  [14, 334.8, 24.9, 0.88],
  [15, 268.45, 20.1, 1.04],
  [16, 352.6, 26.3, 0.97],
  [17, 529.9, 38.7, 1.09],
  [18, 596.25, 43.4, 1.03],
  [19, 478.6, 35.2, 0.93],
  [20, 301.15, 22.6, 1.01],
  [21, 164.7, 12.8, 0.86],
]

const pad = (n: number) => String(n).padStart(2, '0')
const round = (n: number, places: number) => Number(n.toFixed(places))

function sampleHours(source: Exclude<DataSource, 'live'>): ForecastHour[] {
  const day = DEMO_DAY[source]
  return PROFILE.map(([hour, baseSales, baseOrders, ratio]) => {
    const missing = source === 'missing-hour' && hour === MISSING_HOUR
    const sales = round(baseSales * day.scale, 2)
    const orders = round(baseOrders * day.scale, 1)
    return {
      // Late-evening local hours roll over into the next UTC day.
      hour_start_utc: new Date(Date.UTC(2026, 11, day.dayOfMonth, hour + UTC_OFFSET_HOURS)).toISOString().replace('.000Z', 'Z'),
      hour_start_local: `${day.date}T${pad(hour)}:00:00-0${UTC_OFFSET_HOURS}:00`,
      baseline_sales_usd: sales,
      baseline_order_count: orders,
      actual_sales_usd: missing ? null : round(sales * ratio, 2),
      actual_order_count: missing ? null : Math.round(orders * ratio),
      comparable_dates: ['2026-11-03', '2026-11-10', '2026-11-17', '2026-11-24'],
      prediction_status: 'forecast',
    }
  })
}

function sampleDay(date: string, hours: ForecastHour[]): StaffingInput {
  return {
    local_date: date,
    expected_hours: hours.length,
    estimated_hours: hours.length,
    forecast_sales_usd: round(hours.reduce((s, h) => s + (h.baseline_sales_usd ?? 0), 0), 2),
    forecast_order_count: round(hours.reduce((s, h) => s + (h.baseline_order_count ?? 0), 0), 2),
    status: 'awaiting_labor_guide',
  }
}

export function demoSnapshot(source: Exclude<DataSource, 'live'>): ForecastSnapshot {
  const hours = sampleHours(source)
  return {
    run: {
      store_id: 'clarkston',
      input_kind: 'synthetic',
      timezone: 'America/Detroit',
      baseline_model: 'seasonal_average',
      seasonal_window_weeks: 4,
      training_cutoff_utc_exclusive: null,
    },
    hours,
    staffing_inputs: [sampleDay(DEMO_DAY[source].date, hours)],
  }
}
