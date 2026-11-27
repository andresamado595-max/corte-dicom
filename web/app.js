(() => {
  'use strict';

  const $ = id => document.getElementById(id);
  const controlIds = ['median', 'nlm', 'clahe', 'sharpen', 'colormap'];
  const numberFormat = new Intl.NumberFormat('es', { maximumFractionDigits: 2 });
  const modalityNames = { MR: 'Resonancia magnética', CT: 'Tomografía computarizada', CR: 'Radiografía', DX: 'Radiografía digital', US: 'Ecografía', NM: 'Medicina nuclear', PT: 'Tomografía por emisión de positrones', MG: 'Mamografía', XA: 'Angiografía', RF: 'Fluoroscopia', OT: 'Imagen médica' };
  const bodyNames = { HEAD: 'Cabeza', BRAIN: 'Cerebro', SKULL: 'Cráneo', CHEST: 'Tórax', THORAX: 'Tórax', ABDOMEN: 'Abdomen', PELVIS: 'Pelvis', SPINE: 'Columna', KNEE: 'Rodilla', HAND: 'Mano', FOOT: 'Pie', NECK: 'Cuello', EXTREMITY: 'Extremidad', BREAST: 'Mama' };
  const images = { original: 'original', result: 'result', originala: 'original', denoised: 'denoised', resulta: 'result', edges: 'edges' };
  const viewNames = ['compare', 'analysis'];
  let study = null;
  let displayed = null;
  let operation = null;
  let zoom = 1;
  let pan = { x: 0, y: 0 };
  let activeDrag = null;
  let activeView = 'compare';
  let failed = false;

  function options() {
    return { median: Number($('median').value), nlm: Number($('nlm').value), clahe: Number($('clahe').value), sharpen: $('sharpen').checked, colormap: $('colormap').value };
  }
  const defaults = options();

  function sameOptions(a, b) {
    return controlIds.every(id => a[id] === b[id]);
  }

  function setOptions(values) {
    controlIds.forEach(id => {
      if (id === 'sharpen') $(id).checked = values[id];
      else $(id).value = values[id];
    });
  }

  function setError(message = '') {
    failed = Boolean(message);
    $('alert').textContent = message;
    $('alert').hidden = !message;
  }

  function syncControls() {
    const values = options();
    $('median-val').textContent = values.median === 1 ? 'Sin filtro' : `${values.median} × ${values.median}`;
    $('nlm-val').textContent = numberFormat.format(values.nlm);
    $('clahe-val').textContent = numberFormat.format(values.clahe);
    for (const id of ['median', 'nlm', 'clahe']) {
      const el = $(id);
      el.setAttribute('aria-valuetext', $(`${id}-val`).textContent);
      el.style.setProperty('--progress', `${100 * (Number(el.value) - Number(el.min)) / (Number(el.max) - Number(el.min))}%`);
    }
    const locked = Boolean(operation) || !study;
    const dirty = displayed && !sameOptions(values, displayed.options);
    controlIds.forEach(id => { $(id).disabled = locked; });
    $('apply').disabled = locked || !dirty;
    $('reset').disabled = locked || (sameOptions(values, defaults) && sameOptions(displayed?.options || defaults, defaults));
    $('download').disabled = locked;
    $('open-info').disabled = !study;
    const frames = study?.meta.frames || 1;
    const frame = displayed?.frame ?? 0;
    $('frame-num').max = frames;
    $('frame-num').value = frame + 1;
    $('frame-num').disabled = locked || frames <= 1;
    $('frame-prev').disabled = locked || frame === 0;
    $('frame-next').disabled = locked || frame >= frames - 1;
    $('frame-label').textContent = `${frame + 1} / ${frames}`;
    $('frame-num').setAttribute('aria-valuetext', `Corte ${frame + 1} de ${frames}`);
    const comparison = activeView === 'compare';
    $('zoom-out').disabled = !study || !comparison || zoom <= 1;
    $('zoom-in').disabled = !study || !comparison || zoom >= 3;
    $('zoom-label').textContent = `${comparison ? Math.round(zoom * 100) : 100} %`;
    $('viewer').setAttribute('aria-busy', String(Boolean(operation)));
    $('status').closest('.workspace-status').dataset.state = operation ? 'busy' : failed ? 'error' : dirty ? 'pending' : study ? 'ready' : 'empty';
    $('status').textContent = operation?.label || (failed ? 'Error de procesamiento' : !study ? 'Sin estudio' : dirty ? 'Cambios sin aplicar' : 'Procesamiento completo');
    if (!study && failed && !operation) {
      $('study-title').textContent = 'Sin estudio cargado';
      $('study-source').textContent = 'Estudio DICOM';
    }
  }

  async function request(path, init, signal) {
    let response;
    try {
      response = await fetch(path, { ...init, signal, cache: 'no-store' });
    } catch (error) {
      if (signal.aborted) throw error;
      throw new Error('No se pudo conectar con el servidor del visor. Comprueba la conexión y vuelve a intentarlo.');
    }
    let data;
    try { data = await response.json(); }
    catch { throw new Error(`El servidor devolvió una respuesta inesperada (HTTP ${response.status}).`); }
    if (!response.ok || data.error) throw new Error(typeof data.error === 'string' ? data.error : `No se pudo completar la solicitud (HTTP ${response.status}).`);
    return data;
  }

  async function run(label, work) {
    operation?.controller.abort();
    const job = { label, controller: new AbortController() };
    operation = job;
    setError();
    syncControls();
    try {
      await work(job);
    } catch (error) {
      if (operation === job && !job.controller.signal.aborted) setError(error.message || 'No se pudo procesar el estudio.');
    } finally {
      if (operation === job) {
        operation = null;
        syncControls();
      }
    }
  }

  async function processFrame(candidate, frame, values, job) {
    const signal = job.controller.signal;
    const data = await request('api/process', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: candidate.id, frame, ...values })
    }, signal);
    for (const key of new Set(Object.values(images))) {
      if (typeof data[key] !== 'string' || !data[key].startsWith('data:image/png;base64,')) throw new Error('El servidor devolvió una imagen incompleta.');
    }
    for (const key of ['histOriginal', 'histResult']) {
      if (!Array.isArray(data[key]) || data[key].length !== 256 || !data[key].every(n => Number.isFinite(n) && n >= 0)) throw new Error('El servidor devolvió un histograma incompleto.');
    }
    if (signal.aborted || operation !== job) return false;
    study = candidate;
    displayed = { data, options: { ...values }, frame };
    for (const [id, key] of Object.entries(images)) $(id).src = data[key];
    updateMetadata();
    drawHistograms();
    return true;
  }

  function loadStudy(file) {
    return run(file ? 'Abriendo DICOM…' : 'Cargando ejemplo…', async job => {
      const result = await request(file ? 'api/study' : 'api/demo', file ? {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file
      } : {}, job.controller.signal);
      if (!result.id || !result.meta?.width || !result.meta?.height || !(result.meta.frames >= 1)) throw new Error('El archivo no contiene los datos de imagen necesarios.');
      if (job.controller.signal.aborted) return;
      job.label = 'Procesando imagen…';
      syncControls();
      const initial = Math.floor(result.meta.frames / 2);
      if (await processFrame({ id: result.id, meta: result.meta, demo: !file }, initial, defaults, job)) {
        setOptions(defaults);
        setZoom(1);
      }
    });
  }

  function applyFrame(frame, values) {
    if (!study || !Number.isInteger(frame) || frame < 0 || frame >= study.meta.frames) return;
    return run('Procesando imagen…', job => processFrame(study, frame, values, job));
  }

  function updateMetadata() {
    const m = study.meta;
    const size = `${m.width} × ${m.height}`;
    const modality = modalityNames[m.modality] || m.modality || 'Imagen médica';
    const region = bodyNames[m.bodyPart] || m.bodyPart;
    $('study-title').textContent = study.demo ? 'Atlas cerebral T1' : modality;
    $('study-meta').textContent = [region, `${size} px`, `${m.bits} bits`].filter(Boolean).join(' · ');
    $('study-source').textContent = study.demo ? 'Estudio de ejemplo · MNI152' : 'Archivo DICOM';
    document.querySelectorAll('[data-scan-meta]').forEach(el => { el.textContent = `${m.modality || 'DICOM'} · ${size}`; });
    document.querySelectorAll('[data-scan-index]').forEach(el => { el.textContent = `Corte ${displayed.frame + 1} / ${m.frames}`; });
    const spacing = Array.isArray(m.spacing) && m.spacing.length === 2 ? `${m.spacing.map(v => numberFormat.format(v)).join(' × ')} mm` : 'Sin especificar';
    const rows = [['Modalidad', modality], ['Región anatómica', region || 'Sin especificar'], ['Matriz', `${size} px`], ['Profundidad almacenada', `${m.bits} bits`], ['Cortes', m.frames], ['Espaciado de píxel', spacing]];
    const list = document.createDocumentFragment();
    for (const [name, value] of rows) {
      const term = document.createElement('dt');
      const description = document.createElement('dd');
      term.textContent = name;
      description.textContent = value;
      list.append(term, description);
    }
    $('info-data').replaceChildren(list);
  }

  function drawHistograms() {
    if (!displayed || activeView !== 'analysis') return;
    const { histOriginal, histResult } = displayed.data;
    const maxCount = Math.max(1, ...histOriginal, ...histResult);
    drawHistogram($('hist-before'), histOriginal, maxCount, '#a4b8ca');
    drawHistogram($('hist-after'), histResult, maxCount, '#4cd5b7');
  }

  function drawHistogram(canvas, counts, maxCount, ink) {
    const width = Math.round(canvas.clientWidth), height = Math.round(canvas.clientHeight);
    if (!width || !height) return;
    const scale = Math.min(window.devicePixelRatio || 1, 3);
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.scale(scale, scale);
    const left = 6, right = width - 7, top = 12, bottom = height - 23;
    ctx.strokeStyle = 'rgba(142, 163, 175, .32)';
    ctx.lineWidth = 1;
    [0, 0.5, 1].forEach(v => {
      const y = Math.round(bottom - v * (bottom - top)) + 0.5;
      ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke();
    });
    ctx.beginPath();
    ctx.moveTo(left, bottom);
    const logMaximum = Math.log1p(maxCount);
    counts.forEach((count, i) => ctx.lineTo(left + i / 255 * (right - left), bottom - Math.log1p(count) / logMaximum * (bottom - top)));
    ctx.lineTo(right, bottom); ctx.closePath();
    ctx.fillStyle = ink; ctx.globalAlpha = 0.33; ctx.fill();
    ctx.globalAlpha = 1; ctx.strokeStyle = ink; ctx.stroke();
    ctx.fillStyle = '#a8b8be'; ctx.font = '12px system-ui';
    for (const [value, align] of [[0, 'left'], [128, 'center'], [255, 'right']]) {
      ctx.textAlign = align;
      ctx.fillText(String(value), left + value / 255 * (right - left), height - 5);
    }
    const peak = counts.indexOf(Math.max(...counts));
    canvas.setAttribute('aria-label', `Histograma de intensidades de 0 a 255 con frecuencia en escala logarítmica. El nivel más frecuente es ${peak}, con ${numberFormat.format(counts[peak])} píxeles.`);
    canvas.setAttribute('role', 'img');
    canvas.title = `Frecuencia máxima de la escala común: ${numberFormat.format(maxCount)} píxeles`;
  }

  function setView(name) {
    activeView = name;
    viewNames.forEach(v => {
      const selected = v === name, tab = $(`btn-${v}`);
      $(`${v}-view`).hidden = !selected;
      tab.classList.toggle('active', selected);
      if (tab.getAttribute('role') === 'tab') {
        tab.setAttribute('aria-selected', String(selected));
        tab.tabIndex = selected ? 0 : -1;
      } else tab.setAttribute('aria-pressed', String(selected));
    });
    syncControls();
    requestAnimationFrame(drawHistograms);
  }

  function moveImages() {
    document.querySelectorAll('.zoom-surface').forEach(surface => {
      const img = surface.querySelector('img');
      if (!img) return;
      const dx = pan.x * surface.clientWidth * (zoom - 1) / 2;
      const dy = pan.y * surface.clientHeight * (zoom - 1) / 2;
      surface.tabIndex = zoom > 1 ? 0 : -1;
      img.style.transform = `translate(${dx}px, ${dy}px) scale(${zoom})`;
      surface.style.cursor = zoom > 1 ? activeDrag ? 'grabbing' : 'grab' : '';
      surface.style.touchAction = zoom > 1 ? 'none' : '';
      surface.tabIndex = zoom > 1 ? 0 : -1;
      if (zoom > 1) surface.setAttribute('aria-label', 'Desplaza la imagen ampliada con las flechas del teclado');
      else surface.removeAttribute('aria-label');
    });
  }

  function setZoom(value) {
    zoom = Math.max(1, Math.min(3, value));
    if (zoom === 1) pan = { x: 0, y: 0 };
    moveImages();
    syncControls();
  }

  const clamp = x => Math.max(-1, Math.min(1, x));
  document.querySelectorAll('.zoom-surface').forEach(surface => {
    surface.addEventListener('dragstart', e => e.preventDefault());
    surface.addEventListener('pointerdown', e => {
      if (zoom <= 1 || e.button !== 0 || !e.isPrimary || !e.target.closest('img')) return;
      activeDrag = { id: e.pointerId, x: e.clientX, y: e.clientY, start: { ...pan } };
      surface.setPointerCapture(e.pointerId);
      moveImages();
    });
    surface.addEventListener('pointermove', e => {
      if (!activeDrag || e.pointerId !== activeDrag.id) return;
      const factor = (zoom - 1) / 2;
      pan.x = clamp(activeDrag.start.x + (e.clientX - activeDrag.x) / (surface.clientWidth * factor));
      pan.y = clamp(activeDrag.start.y + (e.clientY - activeDrag.y) / (surface.clientHeight * factor));
      moveImages();
    });
    surface.addEventListener('lostpointercapture', () => { activeDrag = null; moveImages(); });
    surface.addEventListener('keydown', e => {
      if (zoom <= 1) return;
      const delta = { ArrowLeft: [-0.15, 0], ArrowRight: [0.15, 0], ArrowUp: [0, -0.15], ArrowDown: [0, 0.15] }[e.key];
      if (!delta) return;
      e.preventDefault();
      pan.x = clamp(pan.x + delta[0]); pan.y = clamp(pan.y + delta[1]); moveImages();
    });
  });

  viewNames.forEach((name, i) => {
    const tab = $(`btn-${name}`);
    tab.addEventListener('click', () => setView(name));
    tab.addEventListener('keydown', e => {
      if (tab.getAttribute('role') !== 'tab') return;
      let next;
      if (['ArrowLeft', 'ArrowRight'].includes(e.key)) next = viewNames[1 - i];
      if (e.key === 'Home') next = viewNames[0];
      if (e.key === 'End') next = viewNames[1];
      if (!next) return;
      e.preventDefault(); setView(next); $(`btn-${next}`).focus();
    });
  });

  for (const name of ['guide', 'info']) {
    const dialog = $(`${name}-dialog`), opener = $(`open-${name}`);
    opener.addEventListener('click', () => dialog.showModal());
    $(`close-${name}`).addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => opener.focus());
    dialog.addEventListener('click', e => {
      if (e.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (e.clientX < rect.left || e.clientX > rect.right || e.clientY < rect.top || e.clientY > rect.bottom) dialog.close();
    });
  }

  function syncFullscreen() {
    const full = Boolean(document.fullscreenElement) || $('viewer').classList.contains('is-fullscreen');
    $('fullscreen').setAttribute('aria-pressed', String(full));
    const label = full ? 'Salir de pantalla completa' : 'Pantalla completa';
    $('fullscreen').setAttribute('aria-label', label);
    $('fullscreen').title = label;
    requestAnimationFrame(() => { moveImages(); drawHistograms(); });
  }

  $('fullscreen').addEventListener('click', async () => {
    const viewer = $('viewer');
    if (viewer.classList.contains('is-fullscreen')) viewer.classList.remove('is-fullscreen');
    else if (document.fullscreenElement) await document.exitFullscreen().catch(() => {});
    else {
      try { await viewer.requestFullscreen(); }
      catch { viewer.classList.add('is-fullscreen'); }
    }
    syncFullscreen();
  });
  document.addEventListener('fullscreenchange', syncFullscreen);
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && $('viewer').classList.contains('is-fullscreen')) { $('viewer').classList.remove('is-fullscreen'); syncFullscreen(); }
  });

  $('open-file').addEventListener('click', () => $('file-input').click());
  $('file-input').addEventListener('change', e => {
    const file = e.target.files[0];
    e.target.value = '';
    if (file) loadStudy(file);
  });
  $('load-demo').addEventListener('click', () => { $('guide-dialog').close(); loadStudy(null); });
  controlIds.forEach(id => $(id).addEventListener('input', () => { setError(); syncControls(); }));
  $('apply').addEventListener('click', () => applyFrame(displayed.frame, options()));
  $('reset').addEventListener('click', () => {
    setOptions(defaults);
    if (!sameOptions(defaults, displayed.options)) applyFrame(displayed.frame, defaults);
    else { setError(); syncControls(); }
  });
  $('frame-num').addEventListener('input', e => {
    const next = e.target.value;
    $('frame-label').textContent = `${next} / ${study.meta.frames}`;
    e.target.setAttribute('aria-valuetext', `Corte ${next} de ${study.meta.frames}`);
  });
  $('frame-num').addEventListener('change', e => applyFrame(Number(e.target.value) - 1, displayed.options));
  $('frame-prev').addEventListener('click', () => applyFrame(displayed.frame - 1, displayed.options));
  $('frame-next').addEventListener('click', () => applyFrame(displayed.frame + 1, displayed.options));
  $('zoom-in').addEventListener('click', () => setZoom(zoom + 0.25));
  $('zoom-out').addEventListener('click', () => setZoom(zoom - 0.25));
  $('download').addEventListener('click', () => {
    if (!displayed) return;
    const link = document.createElement('a');
    link.href = displayed.data.result;
    link.download = `dicom-lab-corte-${displayed.frame + 1}.png`;
    document.body.append(link); link.click(); link.remove();
  });
  if ('ResizeObserver' in window) {
    const observer = new ResizeObserver(() => { moveImages(); drawHistograms(); });
    observer.observe($('viewer'));
  } else window.addEventListener('resize', () => { moveImages(); drawHistograms(); });

  setView('compare');
  syncFullscreen();
  loadStudy(null);
})();
