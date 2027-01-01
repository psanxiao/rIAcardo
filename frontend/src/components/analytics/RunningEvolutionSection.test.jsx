import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import RunningEvolutionSection from './RunningEvolutionSection';

vi.mock('react-chartjs-2', () => ({
  Chart: ({ type }) => <div data-testid={`mock-chart-${type}`} />,
}));

const sampleEvolution = {
  has_data: true,
  summary: {
    total_runs: 12,
    total_km: 132.5,
    current_ef: 1.268,
    baseline_ef: 1.152,
    ef_change_pct: 10.1,
    cruise_pace_band: '5:08–5:34/km',
    latest_cruise_hr: 148.5,
    baseline_cruise_hr: 160.2,
    cruise_hr_delta: -11.7,
    avg_cadence_recent: 165.4,
    avg_decoupling_recent: 2.3,
  },
  sessions: [
    {
      activity_id: 1,
      date: '2026-09-10',
      month: '2026-09',
      name: 'Oleiros Carrera',
      distance_km: 10.0,
      duration_min: 53.0,
      ascent_m: 30,
      avg_pace: '5:18',
      gap_pace: '5:16',
      avg_hr: 160.0,
      ef: 1.152,
      ef_trend: 1.152,
      cadence_spm: 161.0,
      decoupling_pct: 4.1,
      z1_z2_pct: 20.0,
      flat_cruise_hr: 160.2,
    },
    {
      activity_id: 2,
      date: '2026-12-16',
      month: '2026-12',
      name: 'Oleiros Carrera',
      distance_km: 12.0,
      duration_min: 65.0,
      ascent_m: 40,
      avg_pace: '5:25',
      gap_pace: '5:21',
      avg_hr: 145.0,
      ef: 1.268,
      ef_trend: 1.21,
      cadence_spm: 165.4,
      decoupling_pct: 2.3,
      z1_z2_pct: 58.0,
      flat_cruise_hr: 148.5,
    },
  ],
  monthly: [
    { month: '2026-09', runs: 5, distance_km: 55.8, avg_hr: 160.0, avg_ef: 1.16, flat_cruise_hr: 160.2, avg_cadence: 161.0, avg_z1_z2_pct: 22.0 },
    { month: '2026-12', runs: 7, distance_km: 76.7, avg_hr: 147.0, avg_ef: 1.27, flat_cruise_hr: 148.5, avg_cadence: 165.4, avg_z1_z2_pct: 60.0 },
  ],
  recurring_routes: [
    {
      label: 'Oleiros · Llano (~12.0 km)',
      terrain: 'llano',
      run_count: 6,
      avg_distance_km: 12.0,
      avg_ascent_m: 32,
      first_ef: 1.16,
      latest_ef: 1.27,
      ef_delta_pct: 9.5,
      first_hr: 160.0,
      latest_hr: 146.0,
      hr_delta: -14.0,
      runs: [
        { activity_id: 1, date: '2026-09-10', distance_km: 10.0, avg_pace: '5:18', avg_hr: 160.0, ef: 1.152, ascent_m: 30 },
        { activity_id: 2, date: '2026-12-16', distance_km: 12.0, avg_pace: '5:25', avg_hr: 145.0, ef: 1.268, ascent_m: 40 },
      ],
    },
    {
      label: 'Oleiros · Ondulado (~9.8 km, 90 m D+)',
      terrain: 'ondulado',
      run_count: 4,
      avg_distance_km: 9.8,
      avg_ascent_m: 90,
      first_ef: 1.15,
      latest_ef: 1.28,
      ef_delta_pct: 11.3,
      first_hr: 161.0,
      latest_hr: 147.0,
      hr_delta: -14.0,
      runs: [
        { activity_id: 3, date: '2026-12-08', distance_km: 9.4, avg_pace: '5:14', avg_hr: 150.0, ef: 1.272, ascent_m: 95 },
      ],
    },
  ],
};

describe('RunningEvolutionSection', () => {
  it('renders nothing when there is no running data', () => {
    const { container } = render(<RunningEvolutionSection data={{ has_data: false }} />);
    expect(container.firstChild).toBeNull();
  });

  it('renders KPIs, charts, and switches recurring route tabs', () => {
    render(<RunningEvolutionSection data={sampleEvolution} />);
    expect(screen.getByText('Evolución de Carrera a Pie')).toBeInTheDocument();
    expect(screen.getByText('+10.1%')).toBeInTheDocument();
    expect(screen.getByText('-11.7 bpm')).toBeInTheDocument();
    expect(screen.getByText('Banda 5:08–5:34/km')).toBeInTheDocument();
    expect(screen.getByTestId('mock-chart-line')).toBeInTheDocument();
    expect(screen.getByTestId('mock-chart-bar')).toBeInTheDocument();

    // First route visible by default
    expect(screen.getByText('2026-12-16')).toBeInTheDocument();

    // Switch to second recurring route
    fireEvent.click(screen.getByRole('tab', { name: 'Oleiros · Ondulado (~9.8 km, 90 m D+)' }));
    expect(screen.getByText('2026-12-08')).toBeInTheDocument();
    expect(screen.getByText('+11.3%')).toBeInTheDocument();
  });
});
