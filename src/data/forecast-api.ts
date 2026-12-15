import { api, ApiError } from '@/lib/api'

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
  staffing?: { activity: string; leads: number; line: number; prep: number; headcount: number }
}

export type StaffingInput = {
  local_date: string
  expected_hours: number
  estimated_hours: number
  forecast_sales_usd: number | null
  forecast_order_count: number | null
  status: 'incomplete_forecast' | 'awaiting_labor_guide' | 'sales_target_ready' | 'review_negative_sales' | 'missing_sales_band'
  sales_per_labor_hour?: number | null
  sales_based_labor_hours?: number | null
  recommended_labor_hours?: number
}

export type ForecastSnapshot = {
  run: {
    store_id: string
    forecast_start_date?: string
    created_utc?: string
    last_training_observation?: string
    observed_training_hours?: number
    warnings?: string[]
    ingestion?: { latest_observation: string; unresolved_hours: number } | null
    input_kind: string
    timezone: string
    baseline_model: string
    seasonal_window_weeks: number | null
    training_cutoff_utc_exclusive: string | null
  }
  available_weeks?: string[]
  staffing_guide?: { source: string; staffingEquation: { planningFactor: number } } | null
  hours: ForecastHour[]
  staffing_inputs: StaffingInput[]
}

export async function loadClarkstonForecast(signal: AbortSignal, week: string): Promise<ForecastSnapshot> {
  const params = new URLSearchParams({ store: 'clarkston' })
  if (week) params.set('week', week)
  let snapshot: ForecastSnapshot
  try {
    snapshot = await api<ForecastSnapshot>('/api/forecast/latest?' + params, { signal })
  } catch (error) {
    if (error instanceof ApiError && [401, 403, 404, 409, 422].includes(error.status)) throw error
    throw new Error('Forecast API unavailable or snapshot invalid. Check the backend on port 8000 and retry.')
  }
  if (snapshot.run?.store_id !== 'clarkston' || !Array.isArray(snapshot.hours)
      || !Array.isArray(snapshot.staffing_inputs) || snapshot.staffing_inputs.length === 0) {
    throw new Error('The API did not return a valid Clarkston forecast.')
  }
  return snapshot
}
