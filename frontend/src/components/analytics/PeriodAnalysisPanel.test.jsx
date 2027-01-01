import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import PeriodAnalysisPanel from './PeriodAnalysisPanel';

const { api } = vi.hoisted(() => ({
  api: { post: vi.fn() },
}));

vi.mock('../../services/api', () => ({ default: api }));

describe('PeriodAnalysisPanel', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('requests on-demand analysis with selected period and focus and renders markdown', async () => {
    api.post.mockResolvedValue({
      data: {
        status: 'ok',
        months: 6,
        focus: 'running',
        analysis: '### Evolución sólida corriendo\n\nTu EF subió un 10%.',
      },
    });

    render(<PeriodAnalysisPanel period={6} />);
    expect(screen.getByText('Lectura del Coach IA (6 meses)')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('radio', { name: 'Carrera' }));
    fireEvent.click(screen.getByRole('button', { name: 'Interpretar periodo' }));

    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/api/coach/analyze-period?months=6&focus=running')
    );
    expect(await screen.findByText('Evolución sólida corriendo')).toBeInTheDocument();
    expect(screen.getByText('Tu EF subió un 10%.')).toBeInTheDocument();
  });

  it('clears the analysis when period changes and shows backend errors cleanly', async () => {
    api.post.mockRejectedValueOnce({
      response: { data: { detail: 'No hay suficientes salidas de carrera.' } },
    });

    const { rerender } = render(<PeriodAnalysisPanel period={3} />);
    fireEvent.click(screen.getByRole('button', { name: 'Interpretar periodo' }));
    expect(await screen.findByText('No hay suficientes salidas de carrera.')).toBeInTheDocument();

    rerender(<PeriodAnalysisPanel period={12} />);
    expect(screen.queryByText('No hay suficientes salidas de carrera.')).not.toBeInTheDocument();
    expect(screen.getByText('Lectura del Coach IA (1 año)')).toBeInTheDocument();
  });
});
