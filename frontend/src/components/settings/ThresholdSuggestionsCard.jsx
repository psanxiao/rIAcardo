import { Sparkles, Check, X, ArrowRight, ExternalLink } from 'lucide-react';

const CONFIDENCE_STYLES = {
  high: {
    label: 'Confianza alta',
    cls: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300',
  },
  medium: {
    label: 'Confianza media',
    cls: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300',
  },
};

const ThresholdSuggestionsCard = ({
  suggestions,
  busyId,
  onAccept,
  onDismiss,
}) => {
  if (!suggestions || suggestions.length === 0) return null;

  return (
    <section
      aria-label="Sugerencias de umbrales"
      className="bg-gradient-to-br from-indigo-50 to-amber-50/60 dark:from-indigo-950/40 dark:to-gray-800 rounded-xl shadow-sm border border-indigo-200 dark:border-indigo-800/60 overflow-hidden"
    >
      <div className="p-4 border-b border-indigo-200/70 dark:border-indigo-800/60 flex items-center gap-2">
        <Sparkles className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
        <h2 className="font-semibold text-gray-900 dark:text-white">
          Posibles cambios de umbrales detectados
        </h2>
        <span className="ml-auto text-xs font-semibold px-2 py-0.5 rounded-full bg-indigo-100 text-indigo-700 dark:bg-indigo-900/50 dark:text-indigo-300">
          {suggestions.length}
        </span>
      </div>

      <div className="divide-y divide-indigo-100 dark:divide-indigo-900/40">
        {suggestions.map((s) => {
          const conf = CONFIDENCE_STYLES[s.confidence] || CONFIDENCE_STYLES.medium;
          const isBusy = busyId === s.id;
          const recalcNote = s.metric !== 'threshold_pace';

          return (
            <div
              key={s.id}
              className="p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
            >
              <div className="space-y-1.5 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-bold text-gray-900 dark:text-white">
                    {s.metric_label}
                  </span>
                  <span className={`text-[11px] font-medium px-2 py-0.5 rounded-full ${conf.cls}`}>
                    {conf.label}
                  </span>
                </div>

                <div className="flex items-center gap-2 text-base font-semibold">
                  <span className="text-gray-500 dark:text-gray-400 line-through">
                    {s.current_display}
                  </span>
                  <ArrowRight className="h-4 w-4 text-indigo-500" />
                  <span className="text-indigo-700 dark:text-indigo-300">
                    {s.suggested_display}
                  </span>
                  {recalcNote && (
                    <span className="text-[11px] font-normal text-gray-500 dark:text-gray-400">
                      (recalcula sus zonas)
                    </span>
                  )}
                </div>

                <p className="text-xs text-gray-600 dark:text-gray-300 leading-relaxed">
                  {s.reason}
                  {s.source_activity_id && (
                    <>
                      {' '}
                      <a
                        href={`/activity/${s.source_activity_id}`}
                        className="inline-flex items-center gap-0.5 font-medium text-indigo-600 hover:text-indigo-800 dark:text-indigo-400 dark:hover:text-indigo-300 underline"
                      >
                        Ver actividad
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    </>
                  )}
                </p>
              </div>

              <div className="flex items-center gap-2 flex-shrink-0">
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => onAccept(s.id)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-bold rounded-lg text-white bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 transition-colors"
                >
                  <Check className="h-4 w-4" />
                  {isBusy ? 'Aplicando...' : 'Aplicar'}
                </button>
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => onDismiss(s.id)}
                  className="inline-flex items-center gap-1 px-3 py-2 text-xs font-semibold rounded-lg text-gray-700 bg-white hover:bg-gray-100 border border-gray-300 dark:bg-gray-700 dark:text-gray-200 dark:border-gray-600 dark:hover:bg-gray-600 disabled:opacity-50 transition-colors"
                >
                  <X className="h-4 w-4" />
                  Descartar
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
};

export default ThresholdSuggestionsCard;
