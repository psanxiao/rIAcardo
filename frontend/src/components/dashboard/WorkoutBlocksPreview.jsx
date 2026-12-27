import { useMemo } from 'react';

const ZONE_STYLE = {
  1: { color: 'bg-gray-400 dark:bg-gray-500', height: 28 },
  2: { color: 'bg-blue-500', height: 44 },
  3: { color: 'bg-green-500', height: 60 },
  4: { color: 'bg-yellow-500', height: 76 },
  5: { color: 'bg-orange-500', height: 88 },
  6: { color: 'bg-red-500', height: 96 },
  7: { color: 'bg-red-800', height: 100 },
};

const zoneIntensity = (step) => {
  const zone = step?.target?.zone;
  if (typeof zone === 'string') {
    const matches = zone.match(/\d+/g);
    if (matches && matches.length > 0) {
      const hi = Math.min(7, Math.max(1, Number(matches[matches.length - 1])));
      return hi;
    }
  }
  const kind = (step?.kind || '').toLowerCase();
  if (kind === 'warmup' || kind === 'cooldown' || kind === 'recovery') return 1;
  if (kind === 'interval') return 4;
  return 2;
};

const formatStepShort = (step) => {
  const dur = step.duration_sec
    ? step.duration_sec >= 60
      ? `${Math.round(step.duration_sec / 60)}'`
      : `${step.duration_sec}"`
    : step.distance_m
      ? `${step.distance_m >= 1000 ? `${(step.distance_m / 1000).toFixed(1)}km` : `${step.distance_m}m`}`
      : '';
  const zone = step?.target?.zone ? ` ${step.target.zone}` : '';
  return `${dur}${zone}`.trim();
};

const summarizeSteps = (steps) => {
  return steps
    .map((item) => {
      if (item.kind === 'repeat' && Array.isArray(item.steps)) {
        const inner = item.steps.map(formatStepShort).filter(Boolean).join(' + ');
        return `${item.iterations}×(${inner})`;
      }
      return formatStepShort(item);
    })
    .filter(Boolean)
    .join(' · ');
};

const WorkoutBlocksPreview = ({ structure }) => {
  const { blocks, totalWeight, summary } = useMemo(() => {
    const rawSteps = structure?.steps;
    if (!Array.isArray(rawSteps) || rawSteps.length === 0) {
      return { blocks: [], totalWeight: 0, summary: '' };
    }

    const flat = [];
    for (const item of rawSteps) {
      if (item.kind === 'repeat' && Array.isArray(item.steps)) {
        const reps = Math.min(Math.max(1, Number(item.iterations) || 1), 30);
        for (let i = 0; i < reps; i += 1) {
          for (const sub of item.steps) {
            flat.push(sub);
          }
        }
      } else {
        flat.push(item);
      }
    }

    const weighted = flat.map((s) => {
      const z = zoneIntensity(s);
      const weight = s.duration_sec || (s.distance_m ? Math.max(60, Math.round(s.distance_m / 4)) : 300);
      return {
        weight,
        zone: z,
        style: ZONE_STYLE[z] || ZONE_STYLE[2],
        label: `${s.description || s.kind || 'Bloque'} (${formatStepShort(s)})`,
      };
    });

    const total = weighted.reduce((acc, b) => acc + b.weight, 0);
    return {
      blocks: weighted,
      totalWeight: total,
      summary: summarizeSteps(rawSteps),
    };
  }, [structure]);

  if (blocks.length === 0 || totalWeight <= 0) return null;

  return (
    <div className="mt-2.5 space-y-1">
      <div
        className="flex items-end gap-[2px] h-7 w-full bg-gray-100/80 dark:bg-gray-900/50 rounded-md p-1 overflow-hidden"
        aria-label="Estructura del entrenamiento"
      >
        {blocks.map((b, idx) => (
          <div
            key={idx}
            title={b.label}
            style={{
              width: `${Math.max(1.5, (b.weight / totalWeight) * 100)}%`,
              height: `${b.style.height}%`,
            }}
            className={`${b.style.color} rounded-t-[2px] opacity-90 transition-opacity hover:opacity-100`}
          />
        ))}
      </div>
      {summary && (
        <p className="text-[10px] font-mono text-gray-500 dark:text-gray-400 truncate" title={summary}>
          {summary}
        </p>
      )}
    </div>
  );
};

export default WorkoutBlocksPreview;
