import { useState, useEffect } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Sparkles, ChevronDown, ChevronUp, RefreshCw, X, AlertCircle } from 'lucide-react';
import api from '../../services/api';

const FOCUS_OPTIONS = [
  { id: 'all', label: 'Todo' },
  { id: 'cycling', label: 'Ciclismo' },
  { id: 'running', label: 'Carrera' },
];

const formatPeriodLabel = (months) =>
  months >= 12 ? `${months / 12} año${months > 12 ? 's' : ''}` : `${months} meses`;

const MarkdownComponents = {
  h3: ({ children }) => (
    <h3 className="text-base sm:text-lg font-extrabold text-gray-900 dark:text-white mb-3 tracking-tight">
      {children}
    </h3>
  ),
  h4: ({ children }) => (
    <h4 className="text-xs font-extrabold text-indigo-600 dark:text-indigo-400 mt-5 mb-2 uppercase tracking-wider">
      {children}
    </h4>
  ),
  p: ({ children }) => (
    <p className="text-sm text-gray-700 dark:text-gray-300 leading-relaxed mb-3">{children}</p>
  ),
  ul: ({ children }) => <ul className="space-y-1.5 mb-3 ml-1">{children}</ul>,
  li: ({ children }) => (
    <li className="flex items-start gap-2.5 text-sm text-gray-700 dark:text-gray-300 leading-snug">
      <span className="mt-2 w-1.5 h-1.5 rounded-full bg-indigo-500 shrink-0" />
      <span>{children}</span>
    </li>
  ),
  strong: ({ children }) => <strong className="font-bold text-gray-900 dark:text-white">{children}</strong>,
  blockquote: ({ children }) => (
    <div className="my-3 p-4 bg-indigo-50/70 dark:bg-indigo-900/20 rounded-xl border border-indigo-100 dark:border-indigo-800/60 border-l-4 border-l-indigo-600 [&>ul]:mb-0 [&>p]:mb-1.5 [&>p:last-child]:mb-0">
      {children}
    </div>
  ),
};

const PeriodAnalysisPanel = ({ period }) => {
  const [focus, setFocus] = useState('all');
  const [analysis, setAnalysis] = useState(null);
  const [analyzedMeta, setAnalyzedMeta] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [collapsed, setCollapsed] = useState(false);

  // Clear stale analysis when user switches the period filter
  useEffect(() => {
    setAnalysis(null);
    setAnalyzedMeta(null);
    setError(null);
  }, [period]);

  const handleAnalyze = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.post(`/api/coach/analyze-period?months=${period}&focus=${focus}`);
      setAnalysis(res.data.analysis);
      setAnalyzedMeta({ months: res.data.months, focus: res.data.focus });
      setCollapsed(false);
    } catch (err) {
      const detail = err?.response?.data?.detail || 'No se pudo generar la interpretación del periodo.';
      setError(detail);
    } finally {
      setLoading(false);
    }
  };

  const focusLabel = FOCUS_OPTIONS.find((f) => f.id === (analyzedMeta?.focus || focus))?.label || 'Todo';

  return (
    <section
      aria-label="Interpretación IA del periodo"
      className="bg-gradient-to-r from-indigo-50/90 via-white to-purple-50/60 dark:from-indigo-950/30 dark:via-gray-800 dark:to-purple-950/20 rounded-xl shadow-sm border border-indigo-200/80 dark:border-indigo-800/60 overflow-hidden"
    >
      <div className="p-4 flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div className="flex items-start sm:items-center gap-2.5">
          <div className="p-2 rounded-lg bg-indigo-100 dark:bg-indigo-900/50 text-indigo-600 dark:text-indigo-400 shrink-0">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-gray-900 dark:text-white">
              Lectura del Coach IA ({formatPeriodLabel(period)})
            </h2>
            <p className="text-xs text-gray-500 dark:text-gray-400">
              Análisis bajo demanda de tendencias, evolución y puntos de atención sobre las gráficas de este periodo.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            className="inline-flex rounded-lg bg-white dark:bg-gray-900/60 border border-gray-200 dark:border-gray-700 p-0.5"
            role="radiogroup"
            aria-label="Foco del análisis"
          >
            {FOCUS_OPTIONS.map((opt) => (
              <button
                key={opt.id}
                type="button"
                role="radio"
                aria-checked={focus === opt.id}
                disabled={loading}
                onClick={() => setFocus(opt.id)}
                className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors ${
                  focus === opt.id
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={handleAnalyze}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-bold rounded-lg text-white bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 shadow-sm transition-colors"
          >
            {loading ? (
              <>
                <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                Analizando...
              </>
            ) : (
              <>
                <Sparkles className="h-3.5 w-3.5" />
                {analysis ? 'Regenerar' : 'Interpretar periodo'}
              </>
            )}
          </button>

          {analysis && (
            <>
              <button
                type="button"
                onClick={() => setCollapsed((c) => !c)}
                aria-label={collapsed ? 'Expandir análisis' : 'Contraer análisis'}
                className="p-1.5 rounded-lg text-gray-500 hover:bg-gray-100 dark:text-gray-400 dark:hover:bg-gray-700"
              >
                {collapsed ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
              </button>
              <button
                type="button"
                onClick={() => { setAnalysis(null); setAnalyzedMeta(null); }}
                aria-label="Cerrar análisis"
                className="p-1.5 rounded-lg text-gray-500 hover:bg-gray-100 dark:text-gray-400 dark:hover:bg-gray-700"
              >
                <X className="h-4 w-4" />
              </button>
            </>
          )}
        </div>
      </div>

      {error && (
        <div className="px-4 pb-4">
          <div className="p-3 rounded-lg bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800/50 text-xs text-red-700 dark:text-red-300 flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        </div>
      )}

      {analysis && !collapsed && (
        <div className="px-5 pb-5 pt-3 border-t border-indigo-100 dark:border-indigo-900/50 bg-white/80 dark:bg-gray-900/40">
          {analyzedMeta && (
            <div className="mb-3 flex items-center gap-2 text-[11px] text-gray-400">
              <span className="px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300 font-semibold">
                {formatPeriodLabel(analyzedMeta.months)} · {focusLabel}
              </span>
              <span>Solo en sesión (no se guarda)</span>
            </div>
          )}
          <article className="max-w-none">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={MarkdownComponents}>
              {analysis}
            </ReactMarkdown>
          </article>
        </div>
      )}
    </section>
  );
};

export default PeriodAnalysisPanel;
