import { useEffect, useState } from 'react';
import { Watch, Save } from 'lucide-react';
import toast from 'react-hot-toast';
import api from '../../services/api';

const GarminWorkoutsSettings = () => {
  const [enabled, setEnabled] = useState(false);
  const [cyclingTarget, setCyclingTarget] = useState('power');
  const [runningTarget, setRunningTarget] = useState('pace');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let active = true;
    api
      .get('/api/garmin/workout-settings')
      .then((res) => {
        if (!active || !res?.data) return;
        setEnabled(!!res.data.enabled);
        setCyclingTarget(res.data.cycling_target || 'power');
        setRunningTarget(res.data.running_target || 'pace');
      })
      .catch(() => {
        // Keep safe defaults if endpoint isn't available yet
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const handleSave = async () => {
    setSaving(true);
    try {
      await api.post('/api/garmin/workout-settings', {
        enabled,
        cycling_target: cyclingTarget,
        running_target: runningTarget,
      });
      toast.success('Preferencias de entrenamientos en Garmin guardadas');
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Error al guardar las preferencias de Garmin');
    } finally {
      setSaving(false);
    }
  };

  if (loading) return null;

  return (
    <div className="pt-4 mt-4 border-t border-gray-200 dark:border-gray-700 space-y-3">
      <div className="flex items-center gap-2 text-xs font-bold text-gray-700 dark:text-gray-200">
        <Watch className="h-4 w-4 text-[#007cc3]" />
        <span>Envío de entrenamientos al reloj / Edge</span>
      </div>

      <label className="flex items-start gap-2.5 cursor-pointer">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(e) => setEnabled(e.target.checked)}
          className="mt-0.5 h-4 w-4 rounded border-gray-300 dark:border-gray-600 text-indigo-600 focus:ring-indigo-500"
        />
        <span className="text-xs text-gray-600 dark:text-gray-300 leading-snug">
          Sincronizar automáticamente el plan del Coach IA con el calendario de Garmin Connect
        </span>
      </label>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div>
          <label
            htmlFor="garmin-cycling-target"
            className="block text-[10px] font-bold text-gray-400 uppercase tracking-wider mb-1"
          >
            Objetivo ciclismo
          </label>
          <select
            id="garmin-cycling-target"
            value={cyclingTarget}
            onChange={(e) => setCyclingTarget(e.target.value)}
            className="block w-full text-xs border border-gray-300 dark:border-gray-600 rounded-lg dark:bg-gray-700 dark:text-white py-2 px-2.5"
          >
            <option value="power">Potencia (W)</option>
            <option value="hr">Pulso (bpm)</option>
          </select>
        </div>

        <div>
          <label
            htmlFor="garmin-running-target"
            className="block text-[10px] font-bold text-gray-400 uppercase tracking-wider mb-1"
          >
            Objetivo running
          </label>
          <select
            id="garmin-running-target"
            value={runningTarget}
            onChange={(e) => setRunningTarget(e.target.value)}
            className="block w-full text-xs border border-gray-300 dark:border-gray-600 rounded-lg dark:bg-gray-700 dark:text-white py-2 px-2.5"
          >
            <option value="pace">Ritmo (min/km)</option>
            <option value="hr">Pulso (bpm)</option>
          </select>
        </div>
      </div>

      <button
        type="button"
        onClick={handleSave}
        disabled={saving}
        className="w-full flex justify-center items-center gap-1.5 py-2 px-3 rounded-xl text-xs font-bold text-white bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 transition-colors"
      >
        <Save className="h-3.5 w-3.5" />
        {saving ? 'Guardando...' : 'Guardar envío a Garmin'}
      </button>
    </div>
  );
};

export default GarminWorkoutsSettings;
