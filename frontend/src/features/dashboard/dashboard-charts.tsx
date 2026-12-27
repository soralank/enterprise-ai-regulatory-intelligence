import type { ReactNode } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type {
  DashboardDailyCount,
  DashboardDailySubmissionCount,
} from './types'

const chartDateFormatter = new Intl.DateTimeFormat(undefined, {
  month: 'short',
  day: 'numeric',
  timeZone: 'UTC',
})

function formatChartDate(value: string): string {
  const date = new Date(`${value}T00:00:00.000Z`)
  return Number.isNaN(date.getTime())
    ? value
    : chartDateFormatter.format(date)
}

function ChartPanel({
  children,
  description,
  title,
}: {
  children: ReactNode
  description: string
  title: string
}) {
  return (
    <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 md:p-5">
      <div className="mb-4">
        <h2 className="text-sm font-semibold text-slate-900">{title}</h2>
        <p className="mt-1 text-xs text-slate-500">{description}</p>
      </div>
      {children}
    </section>
  )
}

export default function DashboardCharts({
  exceptions,
  hasOperationalActivity,
  investigations,
  submissions,
}: {
  exceptions: DashboardDailyCount[]
  hasOperationalActivity: boolean
  investigations: DashboardDailyCount[]
  submissions: DashboardDailySubmissionCount[]
}) {
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <ChartPanel
        description="Daily submitted messages by persisted validation result."
        title="Submission activity"
      >
        {hasOperationalActivity ? (
          <div
            aria-label="Daily submissions, valid and invalid"
            className="h-64 min-w-0"
            role="img"
          >
            <ResponsiveContainer height="100%" width="100%">
              <BarChart
                data={submissions}
                margin={{ top: 8, right: 12, left: -18, bottom: 4 }}
              >
                <CartesianGrid
                  stroke="#e2e8f0"
                  strokeDasharray="3 3"
                  vertical={false}
                />
                <XAxis
                  axisLine={false}
                  dataKey="date"
                  tickFormatter={formatChartDate}
                  tickLine={false}
                  tick={{ fill: '#64748b', fontSize: 11 }}
                />
                <YAxis
                  allowDecimals={false}
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: '#64748b', fontSize: 11 }}
                />
                <Tooltip
                  labelFormatter={(value) => formatChartDate(String(value))}
                />
                <Legend />
                <Bar
                  dataKey="valid_count"
                  fill="#047857"
                  name="Valid"
                  stackId="submissions"
                />
                <Bar
                  dataKey="invalid_count"
                  fill="#dc2626"
                  name="Invalid"
                  stackId="submissions"
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <p className="flex h-64 items-center justify-center text-sm text-slate-500">
            No operational activity in this reporting period.
          </p>
        )}
      </ChartPanel>

      <ChartPanel
        description="Persisted exception records and investigation records created each UTC day."
        title="Exception and investigation activity"
      >
        {hasOperationalActivity ? (
          <div
            aria-label="Daily exceptions and persisted investigations"
            className="h-64 min-w-0"
            role="img"
          >
            <ResponsiveContainer height="100%" width="100%">
              <LineChart
                data={exceptions.map((day) => ({
                  date: day.date,
                  exceptions: day.count,
                  investigations: investigations.find(
                    (investigationDay) => investigationDay.date === day.date,
                  )?.count,
                }))}
                margin={{ top: 8, right: 12, left: -18, bottom: 4 }}
              >
                <CartesianGrid
                  stroke="#e2e8f0"
                  strokeDasharray="3 3"
                  vertical={false}
                />
                <XAxis
                  axisLine={false}
                  dataKey="date"
                  tickFormatter={formatChartDate}
                  tickLine={false}
                  tick={{ fill: '#64748b', fontSize: 11 }}
                />
                <YAxis
                  allowDecimals={false}
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: '#64748b', fontSize: 11 }}
                />
                <Tooltip
                  labelFormatter={(value) => formatChartDate(String(value))}
                />
                <Legend />
                <Line
                  dataKey="exceptions"
                  dot={false}
                  name="Exceptions"
                  stroke="#b45309"
                  strokeWidth={2}
                  type="monotone"
                />
                <Line
                  dataKey="investigations"
                  dot={false}
                  name="Persisted investigations"
                  stroke="#475569"
                  strokeWidth={2}
                  type="monotone"
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <p className="flex h-64 items-center justify-center text-sm text-slate-500">
            No operational activity in this reporting period.
          </p>
        )}
      </ChartPanel>
    </div>
  )
}
