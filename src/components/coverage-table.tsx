import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import type { ForecastHour, ForecastSnapshot, StaffingInput } from '@/data/forecast-api'

const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })

export function CoverageTable({ day, hours, clock, guide }: {
  day: StaffingInput
  hours: ForecastHour[]
  clock: Intl.DateTimeFormat
  guide: ForecastSnapshot['staffing_guide']
}) {
  if (!guide) {
    return <p role="note" className="rounded-lg border p-4 text-sm">Staffing is unavailable without a matching labor guide. The class rules apply only to synthetic API forecasts.</p>
  }
  if (day.status !== 'sales_target_ready') {
    return <p role="alert">Staffing withheld. Resolve missing estimates or review the sales inputs first.</p>
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>Recommended crew by hour</CardTitle>
        <p className="text-sm text-muted-foreground">{guide.source} · Round sales ÷ ({currency.format(day.sales_per_labor_hour!)} × {guide.staffingEquation.planningFactor}) up, then cover each station. Opening prep and close-down add separate hours.</p>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader><TableRow>
            {['Local time', 'Activity', 'Sales', 'Shift lead', 'Line cook', 'Prep cook', 'People'].map((label) => <TableHead key={label}>{label}</TableHead>)}
          </TableRow></TableHeader>
          <TableBody>
            {hours.filter((hour) => hour.staffing?.headcount).map((hour) => {
              const crew = hour.staffing!
              return <TableRow key={hour.hour_start_utc}>
                <TableCell>{clock.format(new Date(hour.hour_start_utc))}</TableCell><TableCell>{crew.activity}</TableCell>
                <TableCell>{currency.format(hour.baseline_sales_usd!)}</TableCell>
                <TableCell>{crew.leads}</TableCell><TableCell>{crew.line}</TableCell><TableCell>{crew.prep}</TableCell>
                <TableCell className="font-semibold">{crew.headcount}</TableCell>
              </TableRow>
            })}
          </TableBody>
        </Table>
        <p className="mt-3 text-sm text-muted-foreground">Only staffed hours are shown. Each row covers one hour. These are role counts, before employee assignments and break planning.</p>
      </CardContent>
    </Card>
  )
}
