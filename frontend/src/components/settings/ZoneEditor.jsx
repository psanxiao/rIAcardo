import { Calculator, Zap, Activity, RotateCcw } from 'lucide-react';
import { SectionCard } from '../ui';

const ZoneEditor = ({
  zones,
  zoneType,
  onZoneChange,
  onAutoCalculate,
  title: customTitle,
  tabs,
  activeTab,
  onTabChange,
  hint,
  onClear,
}) => {
  const isPower = zoneType === 'power';
  const accentClass = isPower
    ? 'bg-orange-50 dark:bg-orange-900/10'
    : 'bg-red-50 dark:bg-red-900/10';
  const title = customTitle || (isPower ? 'Zonas de Potencia' : 'Zonas de Pulso');
  const unit = isPower ? 'W' : 'bpm';
  const btnClass = isPower
    ? 'text-orange-700 bg-orange-100 hover:bg-orange-200 dark:bg-orange-900/30 dark:text-orange-400'
    : 'text-red-700 bg-red-100 hover:bg-red-200 dark:bg-red-900/30 dark:text-red-400';
  const IconComp = isPower ? Zap : Activity;

  return (
    <SectionCard icon={IconComp} title={title} accentClass={accentClass} className="border-gray-200 dark:border-gray-700">
      <div className="p-4 overflow-x-auto">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          {tabs && tabs.length > 0 ? (
            <div className="inline-flex rounded-lg bg-gray-100 dark:bg-gray-700/60 p-0.5" role="tablist">
              {tabs.map((tab) => {
                const isActive = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={isActive}
                    onClick={() => onTabChange?.(tab.id)}
                    className={`px-3 py-1 text-xs font-semibold rounded-md transition-colors ${
                      isActive
                        ? 'bg-white dark:bg-gray-800 text-red-700 dark:text-red-400 shadow-sm'
                        : 'text-gray-600 dark:text-gray-300 hover:text-gray-900 dark:hover:text-white'
                    }`}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>
          ) : (
            <div />
          )}
          <div className="flex items-center gap-2">
            {onClear && (
              <button
                type="button"
                onClick={onClear}
                title="Volver a usar las zonas generales"
                className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium rounded-md text-gray-600 bg-gray-100 hover:bg-gray-200 dark:bg-gray-700 dark:text-gray-300 dark:hover:bg-gray-600 transition-colors"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Usar general
              </button>
            )}
            <button
              type="button"
              onClick={onAutoCalculate}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-bold rounded-md transition-colors uppercase tracking-wider ${btnClass}`}
            >
              <Calculator className="h-3.5 w-3.5" />
              Auto-calcular
            </button>
          </div>
        </div>
        {hint && (
          <p className="text-xs text-gray-500 dark:text-gray-400 bg-gray-50 dark:bg-gray-700/40 border border-gray-200 dark:border-gray-700 rounded-md px-3 py-2 mb-3">
            {hint}
          </p>
        )}
        <table className="min-w-full text-sm">
          <thead>
            <tr className="text-left text-gray-500 dark:text-gray-400 border-b dark:border-gray-700">
              <th className="pb-2 font-medium uppercase text-[10px]">Zona</th>
              <th className="pb-2 font-medium uppercase text-[10px]">Min ({unit})</th>
              <th className="pb-2 font-medium uppercase text-[10px]">Max ({unit})</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {zones.map((zone, i) => (
              <tr key={zone.name}>
                <td className="py-3 pr-4">
                  <span className="font-bold text-gray-900 dark:text-white">{zone.name}</span>
                  <div className="text-[10px] text-gray-500 dark:text-gray-400 leading-tight">{zone.label}</div>
                </td>
                <td className="py-2 pr-4">
                  <input
                    type="number"
                    value={zone.min}
                    onChange={(e) => onZoneChange(zoneType, i, 'min', e.target.value)}
                    className="w-20 text-sm border-gray-300 dark:border-gray-600 rounded-md dark:bg-gray-700 dark:text-white py-1 px-2 border"
                  />
                </td>
                <td className="py-2">
                  <input
                    type="number"
                    value={zone.max}
                    onChange={(e) => onZoneChange(zoneType, i, 'max', e.target.value)}
                    className="w-20 text-sm border-gray-300 dark:border-gray-600 rounded-md dark:bg-gray-700 dark:text-white py-1 px-2 border"
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </SectionCard>
  );
};

export default ZoneEditor;