import { useEffect, useState } from 'react'
import { MetricCard, MetricGrid } from '@/components/metric-card'
import { CoverageTable } from '@/components/coverage-table'
import { SalesChart } from '@/components/charts'
import { PageTitle } from '@/components/page-title'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { loadClarkstonForecast, type ForecastHour, type ForecastSnapshot } from '@/data/forecast-api'
import { DATA_SOURCES, demoSnapshot, saveSourceToUrl, sourceFromUrl, type DataSource } from '@/data/forecast-demo'

type LoadState =
  | { status: 'loading' }
  | { status: 'ready'; snapshot: ForecastSnapshot }
  | { status: 'error'; message: string }

const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
const quantity = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 })

/** Undefined (backend not sending actuals yet) and null (no actuals for this hour) both mean "no value". */
const actualOf = (value: number | null | undefined) => (value === undefined ? null : value)
const hasActualFields = (hours: ForecastHour[]) =>
  hours.some((hour) => hour.actual_sales_usd !== undefined || hour.actual_order_count !== undefined)

function setParam(name: string, value: string) {
  const url = new URL(window.location.href)
  if (value) url.searchParams.set(name, value)
  else url.searchParams.delete(name)
  window.history.replaceState(window.history.state, '', url)
}
const getParam = (name: string) => new URLSearchParams(window.location.search).get(name) ?? ''
const localStamp = (iso: string) => new Date(iso).toLocaleString('en-US', {
  timeZone: 'America/Detroit', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
})

export function ClarkstonPreview({ section }: { section: 'forecast' | 'staffing' }) {
  const [load, setLoad] = useState<LoadState>({ status: 'loading' })
  const [showClosed, setShowClosed] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const [week, setWeek] = useState(() => getParam('week'))
  const [selectedDate, setSelectedDate] = useState(() => getParam('day'))
  const [unit, setUnit] = useState<'money' | 'orders'>('money')
  const [source, setSource] = useState<DataSource>(sourceFromUrl)

  useEffect(() => {
    if (source !== 'live') {
      setLoad({ status: 'ready', snapshot: demoSnapshot(source) })
      return
    }
    const controller = new AbortController()
    loadClarkstonForecast(controller.signal, week)
      .then((snapshot) => {
        if (!controller.signal.aborted) setLoad({ status: 'ready', snapshot })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setLoad({
            status: 'error',
            message: error instanceof Error ? error.message : 'The forecast request failed.',
          })
        }
      })
    return () => controller.abort()
  }, [refresh, source, week])

  const title = section === 'forecast' ? 'Clarkston sales forecast' : 'Clarkston staffing recommendations'
  const reload = () => {
    setLoad({ status: 'loading' })
    setRefresh((count) => count + 1)
  }
  const chooseWeek = (next: string) => {
    setParam('week', next)
    setWeek(next)
    setParam('day', '')
    setSelectedDate('')
    setLoad({ status: 'loading' })
  }
  const changeSource = (next: DataSource) => {
    saveSourceToUrl(next)
    setParam('day', '')
    setSelectedDate('')
    setLoad({ status: 'loading' })
    setSource(next)
  }
  const actions = (
    <div className="flex flex-wrap items-center gap-2">
      {source === 'live' && load.status === 'ready' && (
        <label className="flex items-center gap-2 text-sm">
          Forecast week
          <select aria-label="Forecast week" className="rounded-md border bg-background px-3 py-2"
            value={load.snapshot.run.forecast_start_date} onChange={(event) => chooseWeek(event.target.value)}>
            {load.snapshot.available_weeks?.map((d) => <option key={d} value={d}>{d}</option>)}
          </select>
        </label>
      )}
      <label className="flex items-center gap-2 text-sm">
        <span className="sr-only sm:not-sr-only">Data source</span>
        <select
          aria-label="Data source"
          className="rounded-md border bg-background px-3 py-2"
          value={source}
          onChange={(event) => changeSource(event.target.value as DataSource)}
        >
          {DATA_SOURCES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
        </select>
      </label>
      <Button variant="outline" onClick={reload} disabled={load.status === 'loading'}>Refresh</Button>
      {week && source === 'live' && (load.status !== 'ready' || week !== load.snapshot.available_weeks?.[0]) && <Button variant="outline" onClick={() => chooseWeek('')}>Latest week</Button>}
    </div>
  )

  if (load.status !== 'ready') {
    return (
      <>
        <PageTitle title={title} actions={actions} />
        <p role={load.status === 'error' ? 'alert' : 'status'}>
          {load.status === 'error' ? load.message : 'Loading forecast…'}
        </p>
      </>
    )
  }

  const { run, hours, staffing_inputs: days } = load.snapshot
  const dataLabel = source === 'live'
    ? (run.input_kind === 'synthetic' ? 'Synthetic data · API' : run.input_kind === 'azure_sql' ? 'Azure SQL snapshot' : 'Imported CSV snapshot')
    : 'Static sample · Browser only'
  const model = run.seasonal_window_weeks === null
    ? 'Prior-week baseline'
    : run.seasonal_window_weeks + '-week seasonal average'
  const description = [model, run.timezone].join(' · ')
  const day = days.find((item) => item.local_date === selectedDate) ?? days[0]
  const clock = new Intl.DateTimeFormat('en-US', {
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
    timeZone: run.timezone,
  })
  const selectedHours = hours.filter((hour) => hour.hour_start_local.startsWith(day.local_date))
  const showActualColumns = hasActualFields(selectedHours) && selectedHours.some(h => actualOf(h.actual_sales_usd) !== null || actualOf(h.actual_order_count) !== null)

  const hourlyChart = (
    <HourlyChart
      hours={showClosed ? selectedHours : selectedHours.filter(h => h.prediction_status !== 'closed')}
      clock={clock}
      unit={unit}
      onUnit={setUnit}
    />
  )

  return (
    <>
      <PageTitle title={title} description={description} actions={actions} />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-muted-foreground">
        <Badge variant="secondary">{dataLabel}</Badge>
        {run.created_utc && <span>Generated {localStamp(run.created_utc)}</span>}
        {run.last_training_observation && <span>Last training hour {localStamp(run.last_training_observation)}</span>}
        {run.ingestion && <span>Last observation {localStamp(run.ingestion.latest_observation)}</span>}
      </div>
      {!!run.warnings?.length && <p role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
        Stale or historical data · {run.warnings.join(' ')} {run.input_kind === 'synthetic' ? 'Class replay.' : 'Check the source and rerun the refresh.'}
      </p>}
      {!!run.ingestion?.unresolved_hours && <p role="alert">{run.ingestion.unresolved_hours} source hours are unresolved. Missing observations are excluded from averages.</p>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="flex items-center gap-2 text-sm">
          Forecast date
          <select aria-label="Forecast date" className="rounded-md border bg-background px-3 py-2"
            value={day.local_date} onChange={(event) => { setSelectedDate(event.target.value); setParam('day', event.target.value) }}>
            {days.map((item) => <option key={item.local_date} value={item.local_date}>{item.local_date}</option>)}
          </select>
        </label>
        <p className="text-sm text-muted-foreground">{day.estimated_hours} of {day.expected_hours} hours have estimates.</p>
      </div>
      <MetricGrid>
        <MetricCard label="Forecast sales" value={day.forecast_sales_usd === null ? '—' : currency.format(day.forecast_sales_usd)} footer={day.local_date} />
        <MetricCard label="Expected orders" value={day.forecast_order_count === null ? '—' : quantity.format(day.forecast_order_count)} footer="Daily demand" />
        <MetricCard label="Sales-based labor hours" value={day.sales_based_labor_hours?.toFixed(2) ?? '—'}
          footer={day.sales_per_labor_hour ? 'Sales ÷ $' + day.sales_per_labor_hour + ' per labor hour' : 'Needs a guide and full coverage'} />
        <MetricCard label="Recommended hours" value={day.recommended_labor_hours ?? '—'}
          footer={load.snapshot.staffing_guide ? 'Sample · With prep and close' : 'Staffing unavailable'} />
      </MetricGrid>
      {section === 'staffing' ? (
        <>
          <CoverageTable day={day} hours={selectedHours} clock={clock} guide={load.snapshot.staffing_guide} />
          <Card>
            <CardHeader><CardTitle>Hourly forecast vs. actuals</CardTitle></CardHeader>
            <CardContent className="grid gap-4">{hourlyChart}</CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Daily forecast totals</CardTitle></CardHeader>
            <CardContent>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Date</TableHead>
                    <TableHead>Hours with estimates</TableHead>
                    <TableHead>Forecast sales</TableHead>
                    <TableHead>Forecast orders</TableHead>
                    <TableHead>Sales target (hours)</TableHead>
                    <TableHead>Recommended hours</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {days.map((item) => (
                    <TableRow key={item.local_date}>
                      <TableCell>{item.local_date}</TableCell>
                      <TableCell>{item.estimated_hours} / {item.expected_hours}</TableCell>
                      <TableCell>{item.forecast_sales_usd === null ? '—' : currency.format(item.forecast_sales_usd)}</TableCell>
                      <TableCell>{item.forecast_order_count === null ? '—' : quantity.format(item.forecast_order_count)}</TableCell>
                      <TableCell>{item.sales_based_labor_hours?.toFixed(2) ?? '—'}</TableCell>
                      <TableCell>{item.recommended_labor_hours ?? (item.status === 'awaiting_labor_guide' ? 'Guide needed' : 'Review inputs')}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </>
      ) : (
        <Card>
          <CardHeader className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>Hourly estimates</CardTitle>
            {selectedHours.some((h) => h.prediction_status === 'closed') && (
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={showClosed} onChange={(e) => setShowClosed(e.target.checked)} />
                Include closed hours
              </label>
            )}
          </CardHeader>
          <CardContent className="grid gap-4">
            {hourlyChart}
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Local hour</TableHead>
                  <TableHead>Forecast sales</TableHead>
                  {showActualColumns && <TableHead>Actual sales</TableHead>}
                  <TableHead>Forecast orders</TableHead>
                  {showActualColumns && <TableHead>Actual orders</TableHead>}
                  <TableHead>Historical dates used</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {selectedHours.filter(h => showClosed || h.prediction_status !== 'closed').map((hour) => {
                  const actualSales = actualOf(hour.actual_sales_usd)
                  const actualOrders = actualOf(hour.actual_order_count)
                  return (
                    <TableRow key={hour.hour_start_utc}>
                      <TableCell>{clock.format(new Date(hour.hour_start_utc))}</TableCell>
                      <TableCell>{hour.baseline_sales_usd === null ? 'No estimate' : currency.format(hour.baseline_sales_usd)}</TableCell>
                      {showActualColumns && (
                        <TableCell className={actualSales === null ? 'text-muted-foreground' : undefined}>
                          {actualSales === null ? 'Not recorded' : currency.format(actualSales)}
                        </TableCell>
                      )}
                      <TableCell>{hour.baseline_order_count === null ? '—' : quantity.format(hour.baseline_order_count)}</TableCell>
                      {showActualColumns && (
                        <TableCell className={actualOrders === null ? 'text-muted-foreground' : undefined}>
                          {actualOrders === null ? 'Not recorded' : quantity.format(actualOrders)}
                        </TableCell>
                      )}
                      <TableCell className="whitespace-normal">
                        {hour.prediction_status === 'closed' ? 'Closed' : hour.comparable_dates.join(', ') || '—'}
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}
    </>
  )
}

/** Date picker, Sales $/Orders toggle and the hourly forecast-vs-actual chart, shared by Forecast and Schedule. */
function HourlyChart({ hours, clock, unit, onUnit }: {
  hours: ForecastHour[]
  clock: Intl.DateTimeFormat
  unit: 'money' | 'orders'
  onUnit: (unit: 'money' | 'orders') => void
}) {
  // One chart row per forecast hour, so a missing actual never shifts later hours.
  const rows = hours.map((hour) => ({
    hour: clock.format(new Date(hour.hour_start_utc)).replace(':00', ''),
    forecast: unit === 'money' ? hour.baseline_sales_usd : hour.baseline_order_count,
    actual: actualOf(unit === 'money' ? hour.actual_sales_usd : hour.actual_order_count),
  }))
  const anyActual = rows.some((row) => row.actual !== null)
  const missingActuals = anyActual
    ? rows.filter((row, i) => row.forecast !== null && row.actual === null && hours[i].prediction_status !== 'closed').map((row) => row.hour)
    : []
  const measure = unit === 'money' ? 'sales' : 'orders'

  return (
    <>
      <Tabs value={unit} onValueChange={(value) => onUnit(value === 'orders' ? 'orders' : 'money')}>
        <TabsList aria-label="Forecast chart measure">
          <TabsTrigger value="money">Sales $</TabsTrigger>
          <TabsTrigger value="orders">Orders</TabsTrigger>
        </TabsList>
      </Tabs>
      <div role="region" aria-label={`Hourly forecast and actual ${measure} chart`}>
        {rows.length ? <SalesChart data={rows} unit={unit} showActual={anyActual} /> : <p>Closed all day.</p>}
      </div>
      {!anyActual ? (
        <p className="text-sm text-muted-foreground">No actual {measure} are available for this date in this snapshot.</p>
      ) : missingActuals.length > 0 ? (
        <p role="note" className="text-sm text-muted-foreground">
          No actual {measure} recorded for {missingActuals.join(', ')}. The forecast is still shown for {missingActuals.length === 1 ? 'that hour' : 'those hours'}.
        </p>
      ) : null}
    </>
  )
}
