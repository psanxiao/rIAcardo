(() => {
  // 1. Hero Dashboard Mode Switcher (Dark / Light)
  const hudBtns = document.querySelectorAll('.hud-btn[data-hero-mode]');
  const heroImg = document.getElementById('hero-img');
  const heroScreen = document.getElementById('hero-screen');

  const heroModes = {
    dark: {
      src: 'assets/img/hero-dashboard-dark.webp',
      full: 'assets/img/full-dashboard-dark.webp',
      caption: 'Dashboard principal — Modo oscuro (vista completa)',
    },
    light: {
      src: 'assets/img/hero-dashboard-light.webp',
      full: 'assets/img/full-dashboard-light.webp',
      caption: 'Dashboard principal — Modo claro (vista completa)',
    },
  };

  hudBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      const mode = btn.dataset.heroMode;
      const cfg = heroModes[mode];
      if (!cfg) return;
      hudBtns.forEach((b) => {
        const active = b.dataset.heroMode === mode;
        b.classList.toggle('active', active);
        b.setAttribute('aria-pressed', String(active));
      });
      heroImg.style.opacity = '0.25';
      setTimeout(() => {
        heroImg.src = cfg.src;
        heroScreen.dataset.lightboxSrc = cfg.full;
        heroScreen.dataset.lightboxCaption = cfg.caption;
        heroImg.style.opacity = '1';
      }, 90);
    });
  });

  // 2. Interactive Screen Explorer
  const screens = {
    analytics: {
      route: '/analytics · 3 meses – 2 años',
      title: 'Estado de forma, evolución en carrera y lectura IA',
      desc: 'Controla tu evolución a medio y largo plazo con el PMC (CTL, ATL y TSB), volumen, zonas por deporte, curva MMP, eficiencia aeróbica en bici y carrera (GAP/FC) y una interpretación IA bajo demanda del periodo.',
      bullets: [
        'Lectura del Coach IA bajo demanda sobre el periodo (foco Todo, Ciclismo o Carrera).',
        'Evolución longitudinal de carrera: EF (GAP/FC), pulso a ritmo crucero y rutas repetidas.',
        'Curva MMP (1 s – 2 h), perfil fisiológico automático y reserva anaeróbica W\'.',
        'PMC configurable (42d CTL / 7d ATL) y distribución de zonas de potencia y FC.',
      ],
      src: 'assets/img/tab-analytics.webp',
      full: 'assets/img/full-analytics.webp',
      caption: 'Analytics — Lectura IA del periodo, PMC, MMP, EF bici y evolución de carrera (vista completa)',
    },
    cycling: {
      route: '/activity/:id · ciclismo',
      title: 'Series de umbral, W\'bal y detección de FTP',
      desc: 'Cada salida en bici reúne mapa GPS, altimetría, potencia y pulso sincronizados, vaciado de reserva anaeróbica W\'bal segundo a segundo, vueltas y el informe individual del Coach IA.',
      bullets: [
        'Aviso automático si un bloque de 20 min supera tu FTP o LTHR.',
        'Curva W\'bal (modelo de Skiba) en intervalos y puertos.',
        'Zonas de potencia Coggan (Z1–Z7) y tabla completa de vueltas.',
        'Exclusión en un clic de picos erróneos de potenciómetro.',
      ],
      src: 'assets/img/tab-cycling.webp',
      full: 'assets/img/full-cycling.webp',
      caption: 'Detalle de ciclismo — Series de umbral con W\'bal, mapa y Coach IA (vista completa)',
    },
    running: {
      route: '/activity/:id · running',
      title: 'Ritmo GAP, desacoplamiento y splits sin pausas',
      desc: 'La vista de carrera a pie calcula tu ritmo ajustado por pendiente (GAP), evalúa la deriva cardiaca primera vs. segunda mitad y genera splits por kilómetro excluyendo paradas.',
      bullets: [
        'Desacoplamiento cardiaco (%) y ritmo equivalente en llano (GAP).',
        'Mejores esfuerzos automáticos en 1 km, 5 km, 10 km y 20 min.',
        'Splits por kilómetro con pulso medio superpuesto.',
        'Ritmo, pulso, cadencia (spm) y ruta GPS sincronizados.',
      ],
      src: 'assets/img/tab-running.webp',
      full: 'assets/img/full-running.webp',
      caption: 'Detalle de running — GAP, desacoplamiento, splits y mapa GPS (vista completa)',
    },
    weekly: {
      route: '/semana · resumen semanal',
      title: 'Planificado frente a realizado, día a día',
      desc: 'Compara el TSS propuesto por tu Coach IA con el ejecutado cada jornada, consulta el reparto entre ciclismo, running y fuerza, y revisa la evolución semanal de tu carga.',
      bullets: [
        'Gráfica de TSS planificado vs. realizado de lunes a domingo.',
        'Estado diario: Completado, Parcial, Extra o Descanso.',
        'Reparto multideporte con sesiones, TSS y kilómetros.',
        'Contexto de carga con ΔCTL, TSB final y días de descanso.',
      ],
      src: 'assets/img/tab-weekly.webp',
      full: 'assets/img/full-weekly.webp',
      caption: 'Resumen semanal — Plan vs. realizado y reparto multideporte (vista completa)',
    },
    coach: {
      route: '/coach · Groq IA',
      title: 'Informes legibles y plan estructurado de 7 días',
      desc: 'El Coach IA analiza tus últimas semanas, tus umbrales y tu objetivo personal para escribir un informe estructurado, diseñar cada sesión por bloques y enviarla a tu calendario.',
      bullets: [
        'Generación bajo demanda o automática (semanal / quincenal).',
        'Pasos estructurados (calentamiento, series, recuperación, vuelta a la calma).',
        'Perfil visual de bloques en el dashboard y envío directo a Garmin Connect.',
        'Sincronización opcional con tu Google Calendar.',
      ],
      src: 'assets/img/tab-coach.webp',
      full: 'assets/img/full-coach.webp',
      caption: 'Coach IA — Informe semanal y plan de 7 días (vista completa)',
    },
    garmin: {
      route: '/cuenta · Garmin Workouts Sync',
      title: 'Entrenamientos directos a tu reloj o ciclocomputador',
      desc: 'Activa la sincronización de entrenamientos con Garmin Connect y elige si quieres guiarte por potencia o pulso en bicicleta y por ritmo o pulso corriendo. También puedes enviar o quitar cada sesión desde el Dashboard.',
      bullets: [
        'Sube y programa automáticamente sesiones de ciclismo y running en Garmin Connect.',
        'Traduce las zonas de rIAcardo a vatios, m/s o bpm reales en tu reloj / Edge.',
        'Limpieza automática de sesiones sustituidas para no acumular duplicados.',
        'Control individual desde Próximos Entrenamientos (enviar, reintentar o quitar).',
      ],
      src: 'assets/img/tab-garmin-sync.webp',
      full: 'assets/img/full-garmin-sync.webp',
      caption: 'Envío de entrenamientos a Garmin Connect — Configuración y objetivos por deporte',
    },
    calendar: {
      route: '/calendar · histórico mensual',
      title: 'Toda tu temporada mes a mes',
      desc: 'Calendario mensual unificado con salidas de ciclismo, sesiones de running y entrenamiento de fuerza, mostrando duración, distancia, TSS individual y totales del mes.',
      bullets: [
        'Acceso directo al detalle de cada actividad desde el día.',
        'Totales mensuales de actividades, TSS acumulado y horas.',
        'Unifica ciclismo, running y fuerza en una sola vista.',
      ],
      src: 'assets/img/tab-calendar.webp',
      full: 'assets/img/tab-calendar.webp',
      caption: 'Calendario mensual de actividades',
    },
    athlete: {
      route: '/atleta · perfil, umbrales y zonas',
      title: 'Zonas por deporte y detección automática de umbrales',
      desc: 'Configura tu FTP, ritmo umbral y LTHR independientes para ciclismo y carrera a pie. rIAcardo detecta cambios de umbrales tras tus entrenos y te propone aplicarlos recalculando sus zonas en un clic.',
      bullets: [
        'Zonas de pulso separadas para Ciclismo/General y Carrera a pie (con fallback automático).',
        'Detección automática de FTP, LTHR bici/carrera y ritmo umbral con aviso y aceptación en un clic.',
        '7 zonas de potencia (Coggan) y 5 de pulso contiguas sin huecos, editables y autocalculables.',
        'Predicciones Critical Power (1m–60m), Riegel (5K–Maratón) y planificación automática.',
      ],
      src: 'assets/img/tab-athlete.webp',
      full: 'assets/img/full-athlete.webp',
      caption: 'Perfil del atleta — Sugerencias de umbrales, zonas por deporte y predicciones (vista completa)',
    },
  };

  const tabBtns = document.querySelectorAll('.tab-btn[data-tab]');
  const exImg = document.getElementById('explorer-img');
  const exFrame = document.getElementById('explorer-frame');
  const exRoute = document.getElementById('explorer-route');
  const exTitle = document.getElementById('explorer-title');
  const exDesc = document.getElementById('explorer-desc');
  const exList = document.getElementById('explorer-list');
  const exZoom = document.getElementById('explorer-zoom');

  function activateTab(key) {
    const item = screens[key];
    if (!item) return;
    tabBtns.forEach((b) => {
      const active = b.dataset.tab === key;
      b.classList.toggle('active', active);
      b.setAttribute('aria-selected', String(active));
    });
    exRoute.textContent = item.route;
    exTitle.textContent = item.title;
    exDesc.textContent = item.desc;
    exList.innerHTML = item.bullets.map((b) => `<li><span>${b}</span></li>`).join('');
    exImg.style.opacity = '0.25';
    setTimeout(() => {
      exImg.src = item.src;
      exImg.alt = item.caption;
      exFrame.dataset.lightboxSrc = item.full;
      exFrame.dataset.lightboxCaption = item.caption;
      exZoom.dataset.lightboxSrc = item.full;
      exZoom.dataset.lightboxCaption = item.caption;
      exImg.style.opacity = '1';
    }, 90);
  }

  tabBtns.forEach((b) => b.addEventListener('click', () => activateTab(b.dataset.tab)));

  // 3. Lightbox
  const lightbox = document.getElementById('lightbox');
  const lbImg = document.getElementById('lightbox-img');
  const lbCaption = document.getElementById('lightbox-caption');
  const lbClose = document.getElementById('lightbox-close');
  const lbBody = document.getElementById('lightbox-body');

  function openLightbox(src, caption) {
    if (!src) return;
    lbImg.src = src;
    lbImg.alt = caption || 'Captura de rIAcardo';
    lbCaption.textContent = caption || 'Vista completa';
    lightbox.classList.add('open');
    lightbox.setAttribute('aria-hidden', 'false');
    lbBody.scrollTop = 0;
    document.body.style.overflow = 'hidden';
  }

  function closeLightbox() {
    lightbox.classList.remove('open');
    lightbox.setAttribute('aria-hidden', 'true');
    document.body.style.overflow = '';
  }

  document.addEventListener('click', (e) => {
    const trigger = e.target.closest('[data-lightbox-src]');
    if (trigger) {
      e.preventDefault();
      openLightbox(trigger.dataset.lightboxSrc, trigger.dataset.lightboxCaption);
    }
  });

  lbClose.addEventListener('click', closeLightbox);
  lbBody.addEventListener('click', (e) => {
    if (e.target === lbBody) closeLightbox();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && lightbox.classList.contains('open')) closeLightbox();
  });

  // 4. Copy quickstart
  const copyBtn = document.getElementById('copy-quickstart');
  const cmd = `git clone https://github.com/psanxiao/rIAcardo.git
cd rIAcardo && cp .env.example .env
docker compose up -d db
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cd frontend && npm install --legacy-peer-deps && npm run build && cd ..
./run_service.sh`;

  if (copyBtn) {
    copyBtn.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(cmd);
        copyBtn.classList.add('copied');
        copyBtn.textContent = 'Copiado';
        setTimeout(() => {
          copyBtn.classList.remove('copied');
          copyBtn.textContent = 'Copiar';
        }, 1800);
      } catch {}
    });
  }
})();
