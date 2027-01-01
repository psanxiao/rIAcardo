import { useState, useEffect, useMemo, useCallback } from 'react';
import toast from 'react-hot-toast';
import api from '../services/api';
import { Spinner } from '../components/ui';
import ZoneEditor from '../components/settings/ZoneEditor';
import PlanningSchedule from '../components/settings/PlanningSchedule';
import ThresholdSuggestionsCard from '../components/settings/ThresholdSuggestionsCard';
import { Save, AlertCircle, User, Target, Brain, Sparkles } from 'lucide-react';

const Atleta = () => {
  const [settings, setSettings] = useState({
    ftp: '',
    lthr: '',
    run_lthr: '',
    weight: '',
    age: '',
    threshold_pace: '',
    athlete_context: '',
    athlete_goal: '',
  });
  const [powerZones, setPowerZones] = useState([]);
  const [hrZones, setHrZones] = useState([]);
  const [runHrZones, setRunHrZones] = useState([]);
  const [activeHrTab, setActiveHrTab] = useState('hr');
  const [thresholdSuggestions, setThresholdSuggestions] = useState([]);
  const [busySuggestionId, setBusySuggestionId] = useState(null);
  const [checkingThresholds, setCheckingThresholds] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [racePredictions, setRacePredictions] = useState(null);
  const [message, setMessage] = useState({ type: '', text: '' });

  // Helpers to convert between m/s and min/km
  const msToPace = (ms) => {
    if (!ms || isNaN(ms) || parseFloat(ms) === 0) return "";
    const totalSeconds = 1000 / parseFloat(ms);
    const minutes = Math.floor(totalSeconds / 60);
    const seconds = Math.round(totalSeconds % 60);
    return `${minutes}:${seconds.toString().padStart(2, '0')}`;
  };

  const paceToMs = (paceStr) => {
    if (!paceStr || typeof paceStr !== 'string') return 0;
    const parts = paceStr.split(':');
    if (parts.length === 2) {
      const mins = parseInt(parts[0]);
      const secs = parseInt(parts[1]);
      if (isNaN(mins) || isNaN(secs) || (mins === 0 && secs === 0)) return 0;
      return 1000 / (mins * 60 + secs);
    }
    const val = parseFloat(paceStr);
    if (isNaN(val) || val === 0) return 0;
    return 1000 / (val * 60);
  };

  const defaultPowerZones = useMemo(() => [
    { name: 'Z1', label: 'Recuperación Activa', min: 0, max: 0 },
    { name: 'Z2', label: 'Resistencia', min: 0, max: 0 },
    { name: 'Z3', label: 'Tempo', min: 0, max: 0 },
    { name: 'Z4', label: 'Umbral Lactato', min: 0, max: 0 },
    { name: 'Z5', label: 'VO2 Máx', min: 0, max: 0 },
    { name: 'Z6', label: 'Capacidad Anaeróbica', min: 0, max: 0 },
    { name: 'Z7', label: 'Neuromuscular', min: 0, max: 9999 },
  ], []);

  const defaultHrZones = useMemo(() => [
    { name: 'Z1', label: 'Recuperación Activa', min: 0, max: 0 },
    { name: 'Z2', label: 'Aeróbico', min: 0, max: 0 },
    { name: 'Z3', label: 'Tempo', min: 0, max: 0 },
    { name: 'Z4', label: 'Sub-Umbral', min: 0, max: 0 },
    { name: 'Z5', label: 'Umbral / Anaeróbico', min: 0, max: 250 },
  ], []);

  useEffect(() => {
    api.get('/api/analysis/race-predictions').then(r => setRacePredictions(r.data)).catch(() => {});
  }, []);

  const fetchSettings = useCallback(async () => {
    try {
      const res = await api.get('/api/settings');
      setSettings({
        ftp: res.data.ftp || '',
        lthr: res.data.lthr || '',
        run_lthr: res.data.run_lthr || '',
        weight: res.data.weight || '',
        age: res.data.age || '',
        threshold_pace: msToPace(res.data.threshold_pace),
        athlete_context: res.data.athlete_context || '',
        athlete_goal: res.data.athlete_goal || '',
      });
      
      if (res.data.power_zones) {
        setPowerZones(typeof res.data.power_zones === 'string' ? JSON.parse(res.data.power_zones) : res.data.power_zones);
      } else {
        setPowerZones(defaultPowerZones);
      }

      if (res.data.hr_zones) {
        setHrZones(typeof res.data.hr_zones === 'string' ? JSON.parse(res.data.hr_zones) : res.data.hr_zones);
      } else {
        setHrZones(defaultHrZones);
      }

      if (res.data.run_hr_zones) {
        setRunHrZones(typeof res.data.run_hr_zones === 'string' ? JSON.parse(res.data.run_hr_zones) : res.data.run_hr_zones);
      } else {
        setRunHrZones(defaultHrZones.map(z => ({ ...z })));
      }

    } catch (err) {
      console.error('Error al cargar los datos del atleta', err);
      setMessage({ type: 'error', text: 'Error al cargar los datos del atleta.' });
    } finally {
      setLoading(false);
    }
  }, [defaultPowerZones, defaultHrZones]);

  useEffect(() => {
    fetchSettings();
    api.get('/api/settings/threshold-suggestions')
      .then((r) => setThresholdSuggestions(Array.isArray(r.data) ? r.data : []))
      .catch(() => {});
  }, [fetchSettings]);

  const handleCheckThresholds = async () => {
    setCheckingThresholds(true);
    try {
      const res = await api.post('/api/settings/threshold-suggestions/check');
      const items = Array.isArray(res.data) ? res.data : [];
      setThresholdSuggestions(items);
      if (items.length === 0) {
        toast.success('Tus umbrales actuales encajan con tus últimos entrenos.');
      } else {
        toast.success(`Detectada${items.length > 1 ? 's' : ''} ${items.length} propuesta${items.length > 1 ? 's' : ''} de ajuste.`);
      }
    } catch (err) {
      console.error('Error al comprobar umbrales', err);
      toast.error('No se pudieron comprobar los umbrales.');
    } finally {
      setCheckingThresholds(false);
    }
  };

  const handleAcceptSuggestion = async (suggestionId) => {
    setBusySuggestionId(suggestionId);
    try {
      await api.post(`/api/settings/threshold-suggestions/${suggestionId}/accept`, {
        recalc_zones: true,
      });
      setThresholdSuggestions((prev) => prev.filter((s) => s.id !== suggestionId));
      await fetchSettings();
      api.get('/api/analysis/race-predictions').then(r => setRacePredictions(r.data)).catch(() => {});
      toast.success('Umbral y zonas actualizados.');
    } catch (err) {
      console.error('Error al aplicar sugerencia', err);
      toast.error('No se pudo aplicar el cambio de umbral.');
    } finally {
      setBusySuggestionId(null);
    }
  };

  const handleDismissSuggestion = async (suggestionId) => {
    setBusySuggestionId(suggestionId);
    try {
      await api.post(`/api/settings/threshold-suggestions/${suggestionId}/dismiss`);
      setThresholdSuggestions((prev) => prev.filter((s) => s.id !== suggestionId));
    } catch (err) {
      console.error('Error al descartar sugerencia', err);
      toast.error('No se pudo descartar la sugerencia.');
    } finally {
      setBusySuggestionId(null);
    }
  };

  const calculatePowerZones = () => {
    const ftp = parseInt(settings.ftp);
    if (!ftp || isNaN(ftp)) {
      toast.error("Por favor, introduce un FTP válido primero.");
      return;
    }
    const z1Max = Math.round(ftp * 0.55);
    const z2Max = Math.round(ftp * 0.75);
    const z3Max = Math.round(ftp * 0.90);
    const z4Max = Math.round(ftp * 1.05);
    const z5Max = Math.round(ftp * 1.20);
    const z6Max = Math.round(ftp * 1.50);
    const newZones = [
      { name: 'Z1', label: 'Recuperación Activa', min: 0, max: z1Max },
      { name: 'Z2', label: 'Resistencia', min: z1Max + 1, max: z2Max },
      { name: 'Z3', label: 'Tempo', min: z2Max + 1, max: z3Max },
      { name: 'Z4', label: 'Umbral Lactato', min: z3Max + 1, max: z4Max },
      { name: 'Z5', label: 'VO2 Máx', min: z4Max + 1, max: z5Max },
      { name: 'Z6', label: 'Capacidad Anaeróbica', min: z5Max + 1, max: z6Max },
      { name: 'Z7', label: 'Neuromuscular', min: z6Max + 1, max: 9999 },
    ];
    setPowerZones(newZones);
  };

  const calculateHrZones = () => {
    const lthr = parseInt(settings.lthr);
    if (!lthr || isNaN(lthr)) {
      toast.error("Por favor, introduce un Umbral Cardíaco (LTHR) válido primero.");
      return;
    }
    const z1Max = Math.round(lthr * 0.81);
    const z2Max = Math.round(lthr * 0.89);
    const z3Max = Math.round(lthr * 0.94);
    const z4Max = Math.round(lthr * 1.00);
    const newZones = [
      { name: 'Z1', label: 'Recuperación Activa', min: 0, max: z1Max },
      { name: 'Z2', label: 'Aeróbico', min: z1Max + 1, max: z2Max },
      { name: 'Z3', label: 'Tempo', min: z2Max + 1, max: z3Max },
      { name: 'Z4', label: 'Sub-Umbral', min: z3Max + 1, max: z4Max },
      { name: 'Z5', label: 'Umbral / Anaeróbico', min: z4Max + 1, max: 250 },
    ];
    setHrZones(newZones);
  };

  const calculateRunHrZones = () => {
    const runLthr = parseInt(settings.run_lthr);
    if (!runLthr || isNaN(runLthr)) {
      toast.error("Por favor, introduce un Umbral HR Carrera válido primero.");
      return;
    }
    const z1Max = Math.round(runLthr * 0.80);
    const z2Max = Math.round(runLthr * 0.88);
    const z3Max = Math.round(runLthr * 0.93);
    const z4Max = Math.round(runLthr * 1.00);
    const newZones = [
      { name: 'Z1', label: 'Recuperación Activa', min: 0, max: z1Max },
      { name: 'Z2', label: 'Aeróbico', min: z1Max + 1, max: z2Max },
      { name: 'Z3', label: 'Tempo', min: z2Max + 1, max: z3Max },
      { name: 'Z4', label: 'Sub-Umbral', min: z3Max + 1, max: z4Max },
      { name: 'Z5', label: 'Umbral / Anaeróbico', min: z4Max + 1, max: 250 },
    ];
    setRunHrZones(newZones);
  };

  const hasCustomRunHrZones = useMemo(
    () => runHrZones.some(z => z.name !== 'Z5' && z.max > 0),
    [runHrZones]
  );

  const handleClearRunHrZones = () => {
    setRunHrZones(defaultHrZones.map(z => ({ ...z })));
  };

  const handleChange = (e) => {
    const { name, value } = e.target;
    setSettings(prev => ({ ...prev, [name]: value }));
  };

  const handleZoneChange = (type, index, field, value) => {
    const val = value === '' ? 0 : parseInt(value);
    if (type === 'power') {
      const updated = powerZones.map((z, i) => (i === index ? { ...z, [field]: val } : z));
      setPowerZones(updated);
    } else if (type === 'run_hr') {
      const updated = runHrZones.map((z, i) => (i === index ? { ...z, [field]: val } : z));
      setRunHrZones(updated);
    } else {
      const updated = hrZones.map((z, i) => (i === index ? { ...z, [field]: val } : z));
      setHrZones(updated);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSaving(true);
    setMessage({ type: '', text: '' });
    try {
      const payload = {
        ...settings,
        threshold_pace: paceToMs(settings.threshold_pace),
        power_zones: JSON.stringify(powerZones),
        hr_zones: JSON.stringify(hrZones),
        run_hr_zones: hasCustomRunHrZones ? JSON.stringify(runHrZones) : '',
      };
      await api.post('/api/settings', payload);
      setMessage({ type: 'success', text: 'Datos del atleta guardados correctamente.' });
    } catch (err) {
      console.error('Error al guardar los datos del atleta', err);
      setMessage({ type: 'error', text: 'Error al guardar los datos del atleta.' });
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return <Spinner className="h-64" />;
  }

  return (
    <div className="max-w-5xl mx-auto space-y-8 pb-12">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Atleta</h1>
        <p className="text-sm text-gray-600 dark:text-gray-400 mt-1">
          Tu perfil físico, parámetros de rendimiento, zonas y configuración del coach IA.
        </p>
      </div>

      {message.text && (
        <div className={`p-4 rounded-lg flex items-start gap-3 ${
          message.type === 'error' 
            ? 'bg-red-50 text-red-700 dark:bg-red-900/30 dark:text-red-400' 
            : 'bg-green-50 text-green-700 dark:bg-green-900/30 dark:text-green-400'
        }`}>
          {message.type === 'error' && <AlertCircle className="h-5 w-5 flex-shrink-0 mt-0.5" />}
          <p className="text-sm font-medium">{message.text}</p>
        </div>
      )}

      <ThresholdSuggestionsCard
        suggestions={thresholdSuggestions}
        busyId={busySuggestionId}
        onAccept={handleAcceptSuggestion}
        onDismiss={handleDismissSuggestion}
      />

      <form onSubmit={handleSubmit} className="space-y-8">
        
        {/* Bloque 1: Información del Atleta (Física y Rendimiento) */}
        <section className="bg-white dark:bg-gray-800 rounded-xl shadow-sm border border-gray-200 dark:border-gray-700 overflow-hidden">
          <div className="p-4 border-b border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800/50 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <User className="h-5 w-5 text-indigo-500" />
              <h2 className="font-semibold text-gray-900 dark:text-white">Perfil y Rendimiento</h2>
            </div>
            <button
              type="button"
              onClick={handleCheckThresholds}
              disabled={checkingThresholds}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-md text-indigo-700 bg-indigo-50 hover:bg-indigo-100 dark:bg-indigo-900/30 dark:text-indigo-300 dark:hover:bg-indigo-900/50 disabled:opacity-50 transition-colors"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {checkingThresholds ? 'Analizando...' : 'Detectar umbrales'}
            </button>
          </div>
          <div className="p-6">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6">
              <div>
                <label htmlFor="age" className="block text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Edad</label>
                <input
                  type="number"
                  name="age"
                  id="age"
                  value={settings.age}
                  onChange={handleChange}
                  className="mt-1 block w-full sm:text-sm border-gray-300 dark:border-gray-600 rounded-md dark:bg-gray-700 dark:text-white py-2 px-3 border"
                  placeholder="30"
                />
              </div>
              <div>
                <label htmlFor="weight" className="block text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Peso (kg)</label>
                <input
                  type="number"
                  step="0.1"
                  name="weight"
                  id="weight"
                  value={settings.weight}
                  onChange={handleChange}
                  className="mt-1 block w-full sm:text-sm border-gray-300 dark:border-gray-600 rounded-md dark:bg-gray-700 dark:text-white py-2 px-3 border"
                  placeholder="70.5"
                />
              </div>
              <div>
                <label htmlFor="ftp" className="block text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">FTP (W)</label>
                <input
                  type="number"
                  name="ftp"
                  id="ftp"
                  value={settings.ftp}
                  onChange={handleChange}
                  className="mt-1 block w-full sm:text-sm border-gray-300 dark:border-gray-600 rounded-md dark:bg-gray-700 dark:text-white py-2 px-3 border"
                  placeholder="250"
                />
              </div>
              <div>
                <label htmlFor="lthr" className="block text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Umbral HR (bpm)</label>
                <input
                  type="number"
                  name="lthr"
                  id="lthr"
                  value={settings.lthr}
                  onChange={handleChange}
                  className="mt-1 block w-full sm:text-sm border-gray-300 dark:border-gray-600 rounded-md dark:bg-gray-700 dark:text-white py-2 px-3 border"
                  placeholder="165"
                />
                <p className="text-[10px] text-gray-400 mt-1">
                  Ciclismo / general
                </p>
              </div>
              <div>
                <label htmlFor="run_lthr" className="block text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Umbral HR Carrera (bpm)</label>
                <input
                  type="number"
                  name="run_lthr"
                  id="run_lthr"
                  value={settings.run_lthr}
                  onChange={handleChange}
                  className="mt-1 block w-full sm:text-sm border-gray-300 dark:border-gray-600 rounded-md dark:bg-gray-700 dark:text-white py-2 px-3 border"
                  placeholder="178"
                />
                <p className="text-[10px] text-gray-400 mt-1">
                  Opcional; si está vacío usa el general
                </p>
              </div>
              <div>
                <label htmlFor="threshold_pace" className="block text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Ritmo Umbral (min/km)</label>
                <input
                  type="text"
                  name="threshold_pace"
                  id="threshold_pace"
                  value={settings.threshold_pace}
                  onChange={handleChange}
                  className="mt-1 block w-full sm:text-sm border-gray-300 dark:border-gray-600 rounded-md dark:bg-gray-700 dark:text-white py-2 px-3 border"
                  placeholder="4:30"
                />
                <p className="text-[10px] text-gray-400 mt-1">
                  Tu ritmo en el umbral anaeróbico (ej: 4:30)
                </p>
              </div>
            </div>
          </div>
        </section>

        {/* Bloque 2: Gestión de Zonas */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
          <ZoneEditor
            zones={powerZones}
            zoneType="power"
            onZoneChange={handleZoneChange}
            onAutoCalculate={calculatePowerZones}
          />
          <ZoneEditor
            zones={activeHrTab === 'run_hr' ? runHrZones : hrZones}
            zoneType={activeHrTab}
            onZoneChange={handleZoneChange}
            onAutoCalculate={activeHrTab === 'run_hr' ? calculateRunHrZones : calculateHrZones}
            tabs={[
              { id: 'hr', label: 'Ciclismo / General' },
              { id: 'run_hr', label: 'Carrera' },
            ]}
            activeTab={activeHrTab}
            onTabChange={setActiveHrTab}
            hint={
              activeHrTab === 'run_hr' && !hasCustomRunHrZones
                ? 'Sin zonas específicas de carrera: se usarán las de Ciclismo/General (o las derivadas de tu Umbral HR Carrera).'
                : undefined
            }
            onClear={activeHrTab === 'run_hr' && hasCustomRunHrZones ? handleClearRunHrZones : undefined}
          />
        </div>

        {/* Predicciones de Rendimiento */}
        {racePredictions && (racePredictions.cycling?.length > 0 || racePredictions.running?.length > 0) && (
          <section className="bg-white dark:bg-gray-800 rounded-xl shadow-sm border border-gray-200 dark:border-gray-700 overflow-hidden">
            <div className="p-4 border-b border-gray-200 dark:border-gray-700 bg-indigo-50 dark:bg-indigo-900/10 flex items-center gap-2">
              <Target className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
              <h2 className="font-semibold text-gray-900 dark:text-white">Predicciones de Rendimiento</h2>
              <span className="ml-auto text-[10px] text-gray-400">Basado en tus zonas actuales</span>
            </div>
            <div className="p-6 grid grid-cols-1 sm:grid-cols-2 gap-6">
              {racePredictions.cycling?.length > 0 && (
                <div>
                  <p className="text-[10px] font-bold text-gray-400 dark:text-gray-500 uppercase mb-3">Ciclismo (Critical Power)</p>
                  <div className="space-y-2">
                    {racePredictions.cycling.map((p, i) => (
                      <div key={i} className="flex justify-between items-center text-sm">
                        <span className="text-gray-500 dark:text-gray-400">{p.duration_label}</span>
                        <span className="font-bold text-gray-900 dark:text-white">{p.predicted_power_w} W</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {racePredictions.running?.length > 0 && (
                <div>
                  <p className="text-[10px] font-bold text-gray-400 dark:text-gray-500 uppercase mb-3">Running (Riegel)</p>
                  <div className="space-y-2">
                    {racePredictions.running.map((p, i) => (
                      <div key={i} className="flex justify-between items-center text-sm">
                        <span className="text-gray-500 dark:text-gray-400">{p.distance_label}</span>
                        <div className="text-right">
                          <div className="font-bold text-gray-900 dark:text-white">{p.predicted_time}</div>
                          <div className="text-[10px] text-gray-400">{p.predicted_pace}</div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </section>
        )}

        {/* Bloque 3: Configuración del Coach IA (AL FINAL) */}
        <section className="bg-white dark:bg-gray-800 rounded-xl shadow-sm border border-gray-200 dark:border-gray-700 overflow-hidden">
          <div className="p-4 border-b border-gray-200 dark:border-gray-700 bg-indigo-50 dark:bg-indigo-900/10 flex items-center gap-2">
            <Brain className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
            <h2 className="font-semibold text-gray-900 dark:text-white">Configuración Coach IA</h2>
          </div>
          <div className="p-6 space-y-6">
            <div>
              <div className="flex items-center justify-between">
                <label htmlFor="athlete_context" className="block text-sm font-medium text-gray-700 dark:text-gray-300">Contexto y Perfil Deportivo</label>
                <span className="text-xs text-gray-400 dark:text-gray-500">
                  {(settings.athlete_context || '').length} caracteres
                </span>
              </div>
              <textarea
                id="athlete_context"
                name="athlete_context"
                rows={10}
                value={settings.athlete_context}
                onChange={handleChange}
                className="mt-1 shadow-sm focus:ring-indigo-500 focus:border-indigo-500 block w-full sm:text-sm border border-gray-300 dark:border-gray-600 rounded-md dark:bg-gray-700 dark:text-white p-3 resize-y min-h-[220px] leading-relaxed"
                placeholder="Ej: Ciclista amateur de 35 años que compite en marchas cicloturistas. Entreno unas 8-10 horas semanales. Los lunes hago fuerza, martes y jueves salgo en bici 2-3 horas y el fin de semana hago una tirada larga..."
              />
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                Cuanto más detalle des (disponibilidad, lesiones, disciplina, objetivos), mejor será el análisis y el plan del coach.
              </p>
            </div>
            <div>
              <div className="flex items-center justify-between">
                <label htmlFor="athlete_goal" className="flex items-center gap-1.5 text-sm font-medium text-gray-700 dark:text-gray-300">
                  <Target className="h-4 w-4 text-gray-400" />
                  Objetivo Actual
                </label>
                <span className="text-xs text-gray-400 dark:text-gray-500">
                  {(settings.athlete_goal || '').length} caracteres
                </span>
              </div>
              <textarea
                id="athlete_goal"
                name="athlete_goal"
                rows={10}
                value={settings.athlete_goal}
                onChange={handleChange}
                className="mt-1 shadow-sm focus:ring-indigo-500 focus:border-indigo-500 block w-full sm:text-sm border border-gray-300 dark:border-gray-600 rounded-md dark:bg-gray-700 dark:text-white p-3 resize-y min-h-[220px] leading-relaxed"
                placeholder="Ej: Mejorar mi potencia en subidas de 20 minutos de cara a la marcha de junio."
              />
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                Describe el objetivo (carrera, fecha, marca o mantenimiento) con el nivel de detalle que necesites.
              </p>
            </div>
          </div>
        </section>

        <PlanningSchedule />

        <div className="flex justify-end sticky bottom-6 z-10">
          <button
            type="submit"
            disabled={saving}
            className="flex justify-center items-center gap-2 py-3 px-10 border border-transparent shadow-2xl text-lg font-bold rounded-xl text-white bg-indigo-600 hover:bg-indigo-700 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-indigo-500 disabled:opacity-50 transition-all transform hover:scale-105"
          >
            <Save className="h-6 w-6" />
            {saving ? 'Guardando...' : 'Guardar cambios'}
          </button>
        </div>
      </form>
    </div>
  );
};

export default Atleta;
