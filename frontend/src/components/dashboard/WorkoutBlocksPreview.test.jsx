import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import WorkoutBlocksPreview from './WorkoutBlocksPreview';

describe('WorkoutBlocksPreview', () => {
  it('renders intensity bars and compact summary for structured steps with repeats', () => {
    const structure = {
      steps: [
        { kind: 'warmup', duration_sec: 600, target: { metric: 'power', zone: 'Z1-Z2' } },
        {
          kind: 'repeat',
          iterations: 4,
          steps: [
            { kind: 'interval', duration_sec: 240, target: { metric: 'power', zone: 'Z4' } },
            { kind: 'recovery', duration_sec: 180, target: { metric: 'power', zone: 'Z1' } },
          ],
        },
        { kind: 'cooldown', duration_sec: 600, target: { metric: 'power', zone: 'Z1' } },
      ],
    };

    render(<WorkoutBlocksPreview structure={structure} />);
    const container = screen.getByLabelText('Estructura del entrenamiento');
    // 1 warmup + 4*(1 interval + 1 recovery) + 1 cooldown = 10 visual blocks
    expect(container.children).toHaveLength(10);
    expect(screen.getByText("10' Z1-Z2 · 4×(4' Z4 + 3' Z1) · 10' Z1")).toBeInTheDocument();
  });

  it('renders nothing when structure is empty', () => {
    const { container } = render(<WorkoutBlocksPreview structure={null} />);
    expect(container.firstChild).toBeNull();
  });
});
