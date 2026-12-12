import { useEffect, useState } from 'react'
import { SalesChart } from '@/components/charts'
import { PageTitle } from '@/components/page-title'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { loadClarkstonForecast, type ForecastHour, type ForecastSnapshot, type StaffingInput } from '@/data/forecast-api'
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

export function ClarkstonPreview({ section }: { section: 'forecast' | 'staffing' }) {
  const [load, setLoad] = useState<LoadState>({ status: 'loading' })
  const [refresh, setRefresh] = useState(0)
  const [selectedDate, setSelectedDate] = useState('')
  const [unit, setUnit] = useState<'money' | 'orders'>('money')
  const [source, setSource] = useState<DataSource>(sourceFromUrl)

  useEffect(() => {
    if (source !== 'live') {
      setLoad({ status: 'ready', snapshot: demoSnapshot(source) })
      return
    }
    const controller = new AbortController()
    loadClarkstonForecast(controller.signal)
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
  }, [refresh, source])

  const title = section === 'forecast' ? 'Clarkston sales forecast' : 'Clarkston staffing inputs'
  const reload = () => {
    setLoad({ status: 'loading' })
    setRefresh((count) => count + 1)
  }
  const changeSource = (next: DataSource) => {
    saveSourceToUrl(next)
    setSelectedDate('')
    setLoad({ status: 'loading' })
    setSource(next)
  }
  const actions = (
    <div className="flex flex-wrap items-center gap-2">
      {source !== 'live' && <Badge variant="secondary">Sample data</Badge>}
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
    ? (run.input_kind === 'synthetic' ? 'Sample data' : 'Toast export')
    : 'Demo sample (not live)'
  const model = run.seasonal_window_weeks === null
    ? 'Prior-week baseline'
    : run.seasonal_window_weeks + '-week seasonal average'
  const description = [dataLabel, model, run.timezone].join(' · ')
  const day = days.find((item) => item.local_date === selectedDate) ?? days[0]
  const clock = new Intl.DateTimeFormat('en-US', {
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
    timeZone: run.timezone,
  })
  const selectedHours = hours.filter((hour) => hour.hour_start_local.startsWith(day.local_date))
  const showActualColumns = hasActualFields(selectedHours)

  const hourlyChart = (
    <HourlyChart
      days={days}
      day={day}
      hours={selectedHours}
      clock={clock}
      unit={unit}
      onUnit={setUnit}
      onDate={setSelectedDate}
    />
  )

  return (
    <>
      <PageTitle title={title} description={description} actions={actions} />
      {run.training_cutoff_utc_exclusive && (
        <p className="text-sm text-muted-foreground">
          Data cutoff {new Date(run.training_cutoff_utc_exclusive).toLocaleString('en-US', { timeZone: run.timezone })}
        </p>
      )}
      {section === 'staffing' ? (
        <>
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
                    <TableHead>Staffing status</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {days.map((item) => (
                    <TableRow key={item.local_date}>
                      <TableCell>{item.local_date}</TableCell>
                      <TableCell>{item.estimated_hours} / {item.expected_hours}</TableCell>
                      <TableCell>{item.forecast_sales_usd === null ? '—' : currency.format(item.forecast_sales_usd)}</TableCell>
                      <TableCell>{item.forecast_order_count === null ? '—' : quantity.format(item.forecast_order_count)}</TableCell>
                      <TableCell>{item.status === 'awaiting_labor_guide' ? 'Labor guide needed' : 'Incomplete forecast'}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </>
      ) : (
        <Card>
          <CardHeader><CardTitle>Hourly estimates</CardTitle></CardHeader>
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
                {selectedHours.map((hour) => {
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
function HourlyChart({ days, day, hours, clock, unit, onUnit, onDate }: {
  days: StaffingInput[]
  day: StaffingInput
  hours: ForecastHour[]
  clock: Intl.DateTimeFormat
  unit: 'money' | 'orders'
  onUnit: (unit: 'money' | 'orders') => void
  onDate: (date: string) => void
}) {
  // One chart row per forecast hour, so a missing actual never shifts later hours.
  const rows = hours.map((hour) => ({
    hour: clock.format(new Date(hour.hour_start_utc)),
    forecast: unit === 'money' ? hour.baseline_sales_usd : hour.baseline_order_count,
    actual: actualOf(unit === 'money' ? hour.actual_sales_usd : hour.actual_order_count),
  }))
  const anyActual = rows.some((row) => row.actual !== null)
  const missingActuals = anyActual
    ? rows.filter((row) => row.forecast !== null && row.actual === null).map((row) => row.hour)
    : []
  const measure = unit === 'money' ? 'sales' : 'orders'

  return (
    <>
      <label className="flex flex-wrap items-center gap-2 text-sm">
        Forecast date
        <select
          className="rounded-md border bg-background px-3 py-2"
          value={day.local_date}
          onChange={(event) => onDate(event.target.value)}
        >
          {days.map((item) => <option key={item.local_date} value={item.local_date}>{item.local_date}</option>)}
        </select>
      </label>
      <p className="text-sm text-muted-foreground">{day.estimated_hours} of {day.expected_hours} hours have estimates.</p>
      <Tabs value={unit} onValueChange={(value) => onUnit(value === 'orders' ? 'orders' : 'money')}>
        <TabsList aria-label="Forecast chart measure">
          <TabsTrigger value="money">Sales $</TabsTrigger>
          <TabsTrigger value="orders">Orders</TabsTrigger>
        </TabsList>
      </Tabs>
      <div role="region" aria-label={`Hourly forecast and actual ${measure} chart`}>
        <SalesChart data={rows} unit={unit} showActual={anyActual} />
      </div>
      {!anyActual ? (
        <p className="text-sm text-muted-foreground">Actual {measure} will appear here once Toast data is matched to this forecast.</p>
      ) : missingActuals.length > 0 ? (
        <p role="note" className="text-sm text-muted-foreground">
          No actual {measure} recorded for {missingActuals.join(', ')}. The forecast is still shown for {missingActuals.length === 1 ? 'that hour' : 'those hours'}.
        </p>
      ) : null}
    </>
  )
}
