import { useState } from 'react';
import { Chart } from 'react-chartjs-2';
import { Footprints, Heart, Activity, MapPin, TrendingUp, ArrowRight } from 'lucide-react';

const DeltaBadge = ({ value, suffix = '', invertGood = false }) => {
  if (value === null || value === undefined || Number.isNaN(value)) return null;
  const isPositive = value > 0;
  const isGood = invertGood ? value < 0 : value > 0;
  const isNeutral = value === 0;
  const cls = isNeutral
    ? 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300'
    : isGood
      ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300'
      : 'bg-rose-100 text-rose-700 dark:bg-rose-900/40 dark:text-rose-300';
  const sign = isPositive ? '+' : '';
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-bold ${cls}`}>
      {sign}{value}{suffix}
    </span>
  );
};

const RunningEvolutionSection = ({ data }) => {
  const [selectedRouteIdx, setSelectedRouteIdx] = useState(0);

  if (!data || !data.has_data) return null;

  const { summary = {}, sessions = [], monthly = [], recurring_routes: routes = [] } = data;
  const efSessions = sessions.filter((s) => s.ef !== null && s.ef !== undefined);
  const safeRouteIdx = selectedRouteIdx < routes.length ? selectedRouteIdx : 0;
  const activeRoute = routes[safeRouteIdx];

  const commonOptions = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { position: 'top', align: 'end', labels: { boxWidth: 10, font: { size: 10 } } },
    },
    scales: {
      x: { grid: { display: false }, ticks: { font: { size: 9 } } },
      y: { grid: { color: 'rgba(156, 163, 175, 0.1)' }, ticks: { font: { size: 9 } } },
    },
  };

  const efChartData = {
    labels: efSessions.map((s) => s.date),
    datasets: [
      {
        type: 'line',
        label: 'EF por salida',
        data: efSessions.map((s) => s.ef),
        borderColor: 'rgba(16, 185, 129, 0.35)',
        backgroundColor: 'rgba(16, 185, 129, 0.7)',
        borderWidth: 1,
        pointRadius: 3,
        tension: 0.25,
      },
      {
        type: 'line',
        label: 'Tendencia (5 salidas)',
        data: efSessions.map((s) => s.ef_trend),
        borderColor: 'rgb(16, 185, 129)',
        backgroundColor: 'rgba(16, 185, 129, 0.12)',
        borderWidth: 3,
        pointRadius: 0,
        fill: true,
        tension: 0.4,
      },
    ],
  };

  const efChartOptions = {
    ...commonOptions,
    plugins: {
      ...commonOptions.plugins,
      tooltip: {
        callbacks: {
          label: (ctx) => {
            const s = efSessions[ctx.dataIndex];
            if (!s) return ` ${ctx.dataset.label}: ${ctx.raw}`;
            if (ctx.datasetIndex === 1) {
              return ` Tendencia: ${ctx.raw} m/lat`;
            }
            return ` EF: ${s.ef} m/lat · ${s.distance_km} km @ ${s.avg_pace}/km (GAP ${s.gap_pace}/km, ${s.avg_hr} bpm)`;
          },
        },
      },
    },
  };

  const hasCruiseSeries = monthly.some((m) => m.flat_cruise_hr !== null);
  const monthlyChartData = {
    labels: monthly.map((m) => m.month),
    datasets: [
      {
        type: 'bar',
        label: 'Volumen (km)',
        data: monthly.map((m) => m.distance_km),
        backgroundColor: 'rgba(59, 130, 246, 0.35)',
        borderColor: 'rgba(59, 130, 246, 0.7)',
        borderWidth: 1,
        borderRadius: 4,
        yAxisID: 'y',
        order: 2,
      },
      {
        type: 'line',
        label: hasCruiseSeries ? 'FC en llano (ritmo crucero)' : 'FC media (bpm)',
        data: monthly.map((m) => (hasCruiseSeries ? m.flat_cruise_hr : m.avg_hr)),
        borderColor: 'rgb(239, 68, 68)',
        backgroundColor: 'rgb(239, 68, 68)',
        borderWidth: 2.5,
        pointRadius: 4,
        tension: 0.3,
        spanGaps: true,
        yAxisID: 'y1',
        order: 1,
      },
    ],
  };

  const monthlyChartOptions = {
    ...commonOptions,
    interaction: { mode: 'index', intersect: false },
    scales: {
      x: commonOptions.scales.x,
      y: {
        ...commonOptions.scales.y,
        position: 'left',
        title: { display: true, text: 'km', font: { size: 10 } },
      },
      y1: {
        type: 'linear',
        position: 'right',
        grid: { drawOnChartArea: false },
        ticks: { font: { size: 9 } },
        title: { display: true, text: 'bpm', font: { size: 10 } },
      },
    },
  };

  return (
    <section aria-label="Evolución de Carrera a Pie" className="space-y-6">
      <div className="flex items-center gap-2 px-1">
        <Footprints className="h-5 w-5 text-emerald-600 dark:text-emerald-400" />
        <div>
          <h2 className="text-sm font-bold text-gray-800 dark:text-gray-100 uppercase tracking-wider">
            Evolución de Carrera a Pie
          </h2>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Eficiencia aeróbica ajustada por pendiente (GAP/FC), pulso a ritmo crucero y comparativa en recorridos repetidos.
          </p>
        </div>
      </div>

      {/* KPIs */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white dark:bg-gray-800 p-5 rounded-xl shadow-sm border border-gray-100 dark:border-gray-700">
          <div className="flex items-center justify-between gap-2 mb-1">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400">
              EF Carrera (actual)
            </span>
            <DeltaBadge value={summary.ef_change_pct} suffix="%" />
          </div>
          <p className="text-2xl font-black text-emerald-600 dark:text-emerald-400">
            {summary.current_ef ?? '—'}{' '}
            <span className="text-xs font-normal text-gray-400">m/latido</span>
          </p>
          {summary.baseline_ef !== null && summary.baseline_ef !== undefined && (
            <p className="text-[11px] text-gray-400 mt-1">
              Inicio periodo: {summary.baseline_ef} m/latido
            </p>
          )}
        </div>

        <div className="bg-white dark:bg-gray-800 p-5 rounded-xl shadow-sm border border-gray-100 dark:border-gray-700">
          <div className="flex items-center justify-between gap-2 mb-1">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400">
              FC llano (crucero)
            </span>
            <DeltaBadge value={summary.cruise_hr_delta} suffix=" bpm" invertGood />
          </div>
          <p className="text-2xl font-black text-rose-600 dark:text-rose-400">
            {summary.latest_cruise_hr ?? '—'}{' '}
            <span className="text-xs font-normal text-gray-400">bpm</span>
          </p>
          <p className="text-[11px] text-gray-400 mt-1">
            {summary.cruise_pace_band ? `Banda ${summary.cruise_pace_band}` : 'Sin banda llana suficiente'}
          </p>
        </div>

        <div className="bg-white dark:bg-gray-800 p-5 rounded-xl shadow-sm border border-gray-100 dark:border-gray-700">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400 block mb-1">
            Volumen del periodo
          </span>
          <p className="text-2xl font-black text-blue-600 dark:text-blue-400">
            {summary.total_km ?? 0}{' '}
            <span className="text-xs font-normal text-gray-400">km</span>
          </p>
          <p className="text-[11px] text-gray-400 mt-1">
            {summary.total_runs ?? 0} salidas analizadas
          </p>
        </div>

        <div className="bg-white dark:bg-gray-800 p-5 rounded-xl shadow-sm border border-gray-100 dark:border-gray-700">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400 block mb-1">
            Cadencia / Deriva (reciente)
          </span>
          <p className="text-2xl font-black text-indigo-600 dark:text-indigo-400">
            {summary.avg_cadence_recent ?? '—'}{' '}
            <span className="text-xs font-normal text-gray-400">ppm</span>
          </p>
          <p className="text-[11px] text-gray-400 mt-1">
            Deriva aeróbica (GAP): {summary.avg_decoupling_recent !== null && summary.avg_decoupling_recent !== undefined ? `${summary.avg_decoupling_recent}%` : '—'}
          </p>
        </div>
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white dark:bg-gray-800 p-4 sm:p-6 rounded-xl shadow-sm border border-gray-100 dark:border-gray-700">
          <div className="mb-4">
            <h3 className="text-xs font-bold text-gray-500 dark:text-gray-400 uppercase tracking-wider flex items-center gap-2">
              <TrendingUp className="h-4 w-4 text-emerald-500" />
              Eficiencia Aeróbica en Carrera (EF = GAP / FC)
            </h3>
            <p className="text-[10px] text-gray-400 mt-1">
              Metros recorridos por latido ajustados por desnivel. Una curva ascendente indica mejor economía aeróbica.
            </p>
          </div>
          <div className="h-[280px]">
            {efSessions.length > 0 ? (
              <Chart type="line" data={efChartData} options={efChartOptions} />
            ) : (
              <div className="h-full flex items-center justify-center text-xs text-gray-400">
                Sin suficientes sesiones con pulso válido.
              </div>
            )}
          </div>
        </div>

        <div className="bg-white dark:bg-gray-800 p-4 sm:p-6 rounded-xl shadow-sm border border-gray-100 dark:border-gray-700">
          <div className="mb-4">
            <h3 className="text-xs font-bold text-gray-500 dark:text-gray-400 uppercase tracking-wider flex items-center gap-2">
              <Heart className="h-4 w-4 text-rose-500" />
              Volumen Mensual vs. Pulso a Ritmo Fijo
            </h3>
            <p className="text-[10px] text-gray-400 mt-1">
              {summary.cruise_pace_band
                ? `FC media mensual en tramos llanos a ${summary.cruise_pace_band} frente al volumen acumulado.`
                : 'Volumen mensual en kilómetros y frecuencia cardíaca media.'}
            </p>
          </div>
          <div className="h-[280px]">
            {monthly.length > 0 ? (
              <Chart type="bar" data={monthlyChartData} options={monthlyChartOptions} />
            ) : (
              <div className="h-full flex items-center justify-center text-xs text-gray-400">
                Sin datos mensuales suficientes.
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Recurring routes apples-to-apples comparison */}
      {routes.length > 0 && activeRoute && (
        <div className="bg-white dark:bg-gray-800 p-4 sm:p-6 rounded-xl shadow-sm border border-gray-100 dark:border-gray-700 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h3 className="text-xs font-bold text-gray-500 dark:text-gray-400 uppercase tracking-wider flex items-center gap-2">
                <MapPin className="h-4 w-4 text-indigo-500" />
                Comparativa en Recorridos Repetidos
              </h3>
              <p className="text-[10px] text-gray-400 mt-1">
                Salidas agrupadas por zona de inicio y perfil de desnivel para comparar en el mismo terreno.
              </p>
            </div>
            {routes.length > 1 && (
              <div className="inline-flex flex-wrap gap-1.5" role="tablist">
                {routes.map((r, idx) => (
                  <button
                    key={r.label}
                    type="button"
                    role="tab"
                    aria-selected={idx === safeRouteIdx}
                    onClick={() => setSelectedRouteIdx(idx)}
                    className={`px-3 py-1 text-xs font-semibold rounded-md transition-colors ${
                      idx === safeRouteIdx
                        ? 'bg-indigo-600 text-white shadow-sm'
                        : 'bg-gray-100 text-gray-600 hover:bg-gray-200 dark:bg-gray-700 dark:text-gray-300'
                    }`}
                  >
                    {r.label}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-4 text-xs bg-gray-50 dark:bg-gray-900/40 rounded-lg p-3 border border-gray-100 dark:border-gray-700">
            <span className="font-bold text-gray-800 dark:text-gray-100">
              {activeRoute.label} ({activeRoute.run_count} salidas)
            </span>
            <span className="inline-flex items-center gap-1.5 text-gray-600 dark:text-gray-300">
              <Activity className="h-3.5 w-3.5 text-emerald-500" />
              EF: {activeRoute.first_ef} <ArrowRight className="h-3 w-3" />{' '}
              <strong className="text-gray-900 dark:text-white">{activeRoute.latest_ef}</strong>
              <DeltaBadge value={activeRoute.ef_delta_pct} suffix="%" />
            </span>
            <span className="inline-flex items-center gap-1.5 text-gray-600 dark:text-gray-300">
              <Heart className="h-3.5 w-3.5 text-rose-500" />
              FC: {activeRoute.first_hr} <ArrowRight className="h-3 w-3" />{' '}
              <strong className="text-gray-900 dark:text-white">{activeRoute.latest_hr} bpm</strong>
              <DeltaBadge value={activeRoute.hr_delta} suffix=" bpm" invertGood />
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="min-w-full text-xs">
              <thead>
                <tr className="text-left text-gray-500 dark:text-gray-400 border-b dark:border-gray-700 uppercase text-[10px]">
                  <th className="pb-2 pr-4">Fecha</th>
                  <th className="pb-2 pr-4">Distancia</th>
                  <th className="pb-2 pr-4">Ritmo</th>
                  <th className="pb-2 pr-4">FC media</th>
                  <th className="pb-2 pr-4">Desnivel</th>
                  <th className="pb-2">EF (GAP/FC)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {activeRoute.runs.map((r) => (
                  <tr key={r.activity_id} className="hover:bg-gray-50 dark:hover:bg-gray-700/30">
                    <td className="py-2 pr-4 font-medium">
                      <a
                        href={`/activity/${r.activity_id}`}
                        className="text-indigo-600 hover:underline dark:text-indigo-400"
                      >
                        {r.date}
                      </a>
                    </td>
                    <td className="py-2 pr-4 text-gray-700 dark:text-gray-200">{r.distance_km} km</td>
                    <td className="py-2 pr-4 font-mono text-gray-700 dark:text-gray-200">{r.avg_pace}/km</td>
                    <td className="py-2 pr-4 text-gray-700 dark:text-gray-200">{r.avg_hr} bpm</td>
                    <td className="py-2 pr-4 text-gray-500 dark:text-gray-400">{r.ascent_m} m</td>
                    <td className="py-2 font-bold text-emerald-600 dark:text-emerald-400">{r.ef}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
};

export default RunningEvolutionSection;
