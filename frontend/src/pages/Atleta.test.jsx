import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import Atleta from './Atleta';

const { api } = vi.hoisted(() => ({
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn() },
}));

vi.mock('../services/api', () => ({ default: api }));

const settingsData = {
  ftp: 250,
  lthr: 160,
  weight: 70.5,
  age: 30,
  threshold_pace: 3.7, // m/s -> 4:30 min/km
  athlete_context: 'Ciclista amateur de 35 años.',
  athlete_goal: 'Mejorar potencia en subidas.',
  power_zones: [
    { name: 'Z1', label: 'Recuperación Activa', min: 0, max: 100 },
    { name: 'Z2', label: 'Resistencia', min: 100, max: 150 },
    { name: 'Z3', label: 'Tempo', min: 150, max: 190 },
    { name: 'Z4', label: 'Umbral Lactato', min: 190, max: 220 },
    { name: 'Z5', label: 'VO2 Máx', min: 220, max: 250 },
    { name: 'Z6', label: 'Capacidad Anaeróbica', min: 250, max: 300 },
    { name: 'Z7', label: 'Neuromuscular', min: 300, max: 9999 },
  ],
  hr_zones: [
    { name: 'Z1', label: 'Recuperación Activa', min: 0, max: 130 },
    { name: 'Z2', label: 'Aeróbico', min: 130, max: 142 },
    { name: 'Z3', label: 'Tempo', min: 142, max: 149 },
    { name: 'Z4', label: 'Sub-Umbral', min: 149, max: 158 },
    { name: 'Z5', label: 'Umbral / Anaeróbico', min: 158, max: 250 },
  ],
};

const renderAtleta = () => render(<Atleta />);

describe('Atleta', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    api.get.mockImplementation((url) => {
      if (url === '/api/settings') {
        return Promise.resolve({ data: settingsData });
      }
      if (url === '/api/settings/threshold-suggestions') {
        return Promise.resolve({ data: [] });
      }
      // race predictions without results -> block is hidden
      return Promise.resolve({ data: { cycling: [], running: [] } });
    });
  });

  it('loads and displays the physical profile values', async () => {
    renderAtleta();
    expect(await screen.findByRole('heading', { name: 'Atleta' })).toBeInTheDocument();
    expect(screen.getByLabelText('FTP (W)')).toHaveValue(250);
    expect(screen.getByLabelText('Umbral HR (bpm)')).toHaveValue(160);
    expect(screen.getByLabelText('Peso (kg)')).toHaveValue(70.5);
    expect(screen.getByLabelText('Ritmo Umbral (min/km)')).toHaveValue('4:30');
  });

  it('auto-calculates contiguous power and heart rate zones from FTP / LTHR', async () => {
    renderAtleta();
    await screen.findByRole('heading', { name: 'Atleta' });

    const autoCalcButtons = screen.getAllByRole('button', { name: 'Auto-calcular' });
    fireEvent.click(autoCalcButtons[0]); // power: Z1 max = round(250 * 0.55) = 138, Z2 min = 139
    expect(screen.getByDisplayValue('138')).toBeInTheDocument();
    expect(screen.getByDisplayValue('139')).toBeInTheDocument();

    fireEvent.click(autoCalcButtons[1]); // hr: Z2 max = round(160 * 0.89) = 142, Z3 min = 143
    expect(screen.getByDisplayValue('143')).toBeInTheDocument();
  });

  it('configures and saves running-specific LTHR and HR zones', async () => {
    api.post.mockResolvedValue({ data: {} });
    renderAtleta();
    await screen.findByRole('heading', { name: 'Atleta' });

    fireEvent.change(screen.getByLabelText('Umbral HR Carrera (bpm)'), { target: { value: '178' } });
    fireEvent.click(screen.getByRole('tab', { name: 'Carrera' }));

    const autoCalcButtons = screen.getAllByRole('button', { name: 'Auto-calcular' });
    fireEvent.click(autoCalcButtons[1]); // run hr: Z1 max = round(178 * 0.80) = 142, Z2 min = 143, Z4 max = 178
    expect(screen.getByDisplayValue('142')).toBeInTheDocument();
    expect(screen.getByDisplayValue('143')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Guardar cambios' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledTimes(1));

    const [, payload] = api.post.mock.calls[0];
    expect(payload.run_lthr).toBe('178');
    const savedRunZones = JSON.parse(payload.run_hr_zones);
    expect(savedRunZones).toHaveLength(5);
    expect(savedRunZones[0]).toMatchObject({ name: 'Z1', min: 0, max: 142 });
    expect(savedRunZones[1]).toMatchObject({ name: 'Z2', min: 143, max: 157 });
    expect(savedRunZones[3]).toMatchObject({ name: 'Z4', min: 167, max: 178 });
    expect(savedRunZones[4]).toMatchObject({ name: 'Z5', min: 179, max: 250 });
  });

  it('saves the payload converting pace to m/s and serializing zones', async () => {
    api.post.mockResolvedValue({ data: {} });
    renderAtleta();
    await screen.findByRole('heading', { name: 'Atleta' });

    fireEvent.change(screen.getByLabelText('Ritmo Umbral (min/km)'), { target: { value: '4:30' } });
    fireEvent.click(screen.getByRole('button', { name: 'Guardar cambios' }));

    await waitFor(() => expect(api.post).toHaveBeenCalledTimes(1));
    const [url, payload] = api.post.mock.calls[0];
    expect(url).toBe('/api/settings');
    expect(payload.threshold_pace).toBeCloseTo(1000 / 270, 2);
    expect(payload).toMatchObject({ ftp: 250, lthr: 160, run_lthr: '', weight: 70.5, age: 30 });

    expect(JSON.parse(payload.power_zones)[0].max).toBe(100);
    expect(JSON.parse(payload.hr_zones)[3].name).toBe('Z4');
    expect(payload.run_hr_zones).toBe('');
    expect(screen.getByText('Datos del atleta guardados correctamente.')).toBeInTheDocument();
  });

  it('displays pending threshold suggestions and lets the athlete accept or dismiss them', async () => {
    const suggestions = [
      {
        id: 11,
        metric: 'run_lthr',
        metric_label: 'LTHR Carrera',
        current_value: 160,
        suggested_value: 178,
        current_display: '160 bpm',
        suggested_display: '178 bpm',
        confidence: 'high',
        reason: 'Sostuviste 30 min a 182 ppm.',
        source_activity_id: 1248,
        status: 'PENDING',
      },
      {
        id: 12,
        metric: 'threshold_pace',
        metric_label: 'Ritmo Umbral',
        current_value: 3.45,
        suggested_value: 3.70,
        current_display: '4:50/km',
        suggested_display: '4:30/km',
        confidence: 'medium',
        reason: 'Mejora sostenida de EF en diciembre.',
        source_activity_id: null,
        status: 'PENDING',
      },
    ];
    api.get.mockImplementation((url) => {
      if (url === '/api/settings') return Promise.resolve({ data: settingsData });
      if (url === '/api/settings/threshold-suggestions') return Promise.resolve({ data: suggestions });
      return Promise.resolve({ data: { cycling: [], running: [] } });
    });
    api.post.mockResolvedValue({ data: { status: 'ok' } });

    renderAtleta();
    expect(await screen.findByText('Posibles cambios de umbrales detectados')).toBeInTheDocument();
    expect(screen.getByText('178 bpm')).toBeInTheDocument();
    expect(screen.getByText('4:30/km')).toBeInTheDocument();

    // Accept the first suggestion
    const applyButtons = screen.getAllByRole('button', { name: 'Aplicar' });
    fireEvent.click(applyButtons[0]);
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/api/settings/threshold-suggestions/11/accept', {
        recalc_zones: true,
      })
    );
    await waitFor(() => expect(screen.queryByText('178 bpm')).not.toBeInTheDocument());

    // Dismiss the second suggestion
    fireEvent.click(screen.getByRole('button', { name: 'Descartar' }));
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/api/settings/threshold-suggestions/12/dismiss')
    );
    await waitFor(() =>
      expect(screen.queryByText('Posibles cambios de umbrales detectados')).not.toBeInTheDocument()
    );
  });
});