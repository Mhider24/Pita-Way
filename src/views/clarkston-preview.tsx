import { useEffect, useState } from 'react'
import { SalesChart } from '@/components/charts'
import { PageTitle } from '@/components/page-title'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { loadClarkstonForecast, type ForecastSnapshot } from '@/data/forecast-api'

type LoadState =
  | { status: 'loading' }
  | { status: 'ready'; snapshot: ForecastSnapshot }
  | { status: 'error'; message: string }

const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
const quantity = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 })

export function ClarkstonPreview({ section }: { section: 'forecast' | 'staffing' }) {
  const [load, setLoad] = useState<LoadState>({ status: 'loading' })
  const [refresh, setRefresh] = useState(0)
  const [selectedDate, setSelectedDate] = useState('')
  const [unit, setUnit] = useState<'money' | 'orders'>('money')

  useEffect(() => {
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
  }, [refresh])

  const title = section === 'forecast' ? 'Clarkston sales forecast' : 'Clarkston staffing inputs'
  const reload = () => {
    setLoad({ status: 'loading' })
    setRefresh((count) => count + 1)
  }
  const refreshButton = <Button variant="outline" onClick={reload} disabled={load.status === 'loading'}>Refresh</Button>

  if (load.status !== 'ready') {
    return (
      <>
        <PageTitle title={title} actions={refreshButton} />
        <p role={load.status === 'error' ? 'alert' : 'status'}>
          {load.status === 'error' ? load.message : 'Loading forecast…'}
        </p>
      </>
    )
  }

  const { run, hours, staffing_inputs: days } = load.snapshot
  const source = run.input_kind === 'synthetic' ? 'Sample data' : 'Toast export'
  const model = run.seasonal_window_weeks === null
    ? 'Prior-week baseline'
    : run.seasonal_window_weeks + '-week seasonal average'
  const description = [source, model, run.timezone].join(' · ')
  const day = days.find((item) => item.local_date === selectedDate) ?? days[0]
  const clock = new Intl.DateTimeFormat('en-US', {
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
    timeZone: run.timezone,
  })
  const selectedHours = hours.filter((hour) => hour.hour_start_local.startsWith(day.local_date))

  return (
    <>
      <PageTitle title={title} description={description} actions={refreshButton} />
      {run.training_cutoff_utc_exclusive && (
        <p className="text-sm text-muted-foreground">
          Data cutoff {new Date(run.training_cutoff_utc_exclusive).toLocaleString('en-US', { timeZone: run.timezone })}
        </p>
      )}
      {section === 'staffing' ? (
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
      ) : (
        <Card>
          <CardHeader><CardTitle>Hourly estimates</CardTitle></CardHeader>
          <CardContent className="grid gap-4">
            <label className="flex flex-wrap items-center gap-2 text-sm">
              Forecast date
              <select
                className="rounded-md border bg-background px-3 py-2"
                value={day.local_date}
                onChange={(event) => setSelectedDate(event.target.value)}
              >
                {days.map((item) => <option key={item.local_date} value={item.local_date}>{item.local_date}</option>)}
              </select>
            </label>
            <p className="text-sm text-muted-foreground">{day.estimated_hours} of {day.expected_hours} hours have estimates.</p>
            <Tabs value={unit} onValueChange={(value) => setUnit(value === 'orders' ? 'orders' : 'money')}>
              <TabsList aria-label="Forecast chart measure">
                <TabsTrigger value="money">Sales $</TabsTrigger>
                <TabsTrigger value="orders">Orders</TabsTrigger>
              </TabsList>
            </Tabs>
            <div role="region" aria-label={unit === 'money' ? 'Hourly forecast sales chart' : 'Hourly forecast orders chart'}>
              <SalesChart
                data={selectedHours.map((hour) => ({
                  hour: clock.format(new Date(hour.hour_start_utc)),
                  forecast: unit === 'money' ? hour.baseline_sales_usd : hour.baseline_order_count,
                  actual: null,
                }))}
                unit={unit}
                showActual={false}
              />
            </div>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Local hour</TableHead>
                  <TableHead>Forecast sales</TableHead>
                  <TableHead>Forecast orders</TableHead>
                  <TableHead>Historical dates used</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {selectedHours.map((hour) => (
                  <TableRow key={hour.hour_start_utc}>
                    <TableCell>{clock.format(new Date(hour.hour_start_utc))}</TableCell>
                    <TableCell>{hour.baseline_sales_usd === null ? 'No estimate' : currency.format(hour.baseline_sales_usd)}</TableCell>
                    <TableCell>{hour.baseline_order_count === null ? '—' : quantity.format(hour.baseline_order_count)}</TableCell>
                    <TableCell className="whitespace-normal">
                      {hour.prediction_status === 'closed' ? 'Closed' : hour.comparable_dates.join(', ') || '—'}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}
    </>
  )
}
