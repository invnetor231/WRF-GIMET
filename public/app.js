/* WRF GIMET 2KM • ICON — browser UI */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const els = {
    statusDot: $('status-dot'), runStatus: $('run-status'), runInfo: $('run-info'), forecastSpan: $('forecast-span'),
    productCount: $('product-count'), layersCount: $('layers-count'), group: $('group-filter'), product: $('product-select'),
    desc: $('product-description'), hour: $('hour-range'), hourLabel: $('hour-label'), validTime: $('valid-time'),
    legend: $('legend'), refresh: $('refresh-button'), mapTitle: $('map-title'), mapEmpty: $('map-empty'),
    mapCoords: $('map-coords'), mapLayerStatus: $('map-layer-status'), quality: $('quality-notes'),
    soundingPanel: $('sounding-panel'), soundingCaption: $('sounding-caption'), soundingTable: $('sounding-table'),
    skew: $('skewt-wrap'), closeSounding: $('close-sounding'), resolution: $('resolution-label')
  };

  let manifest = null;
  let map = null;
  let overlay = null;
  let activeProduct = null;
  let selectedHour = 0;
  let clickMarker = null;
  let products = [];

  function initMap() {
    map = L.map('map', { zoomControl: true, preferCanvas: true }).setView([-14.2, -52.2], 4);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
    }).addTo(map);
    map.on('click', (e) => requestSounding(e.latlng.lat, e.latlng.lng));
  }

  function formatDate(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short', timeZone: 'UTC' }).format(d) + ' UTC';
  }

  async function loadManifest() {
    els.refresh.disabled = true;
    els.refresh.textContent = 'ATUALIZANDO…';
    try {
      const response = await fetch('/manifest.json?ts=' + Date.now(), { cache: 'no-store' });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      manifest = await response.json();
      products = Array.isArray(manifest.products) ? manifest.products : [];
      renderHeader();
      renderFilters();
      renderNotes();
      updateLayer();
    } catch (err) {
      els.runStatus.textContent = 'ERRO AO LER MANIFESTO';
      els.runInfo.textContent = 'Não foi possível carregar /manifest.json: ' + err.message;
      els.statusDot.classList.remove('ready');
    } finally {
      els.refresh.disabled = false;
      els.refresh.textContent = 'ATUALIZAR MANIFESTO';
    }
  }

  function renderHeader() {
    const isReady = manifest.status === 'ready' || manifest.status === 'partial';
    els.statusDot.classList.toggle('ready', isReady);
    els.runStatus.textContent = manifest.status === 'ready' ? 'RODADA PUBLICADA' :
      manifest.status === 'partial' ? 'RODADA PARCIAL' : 'AGUARDANDO RODADA';
    const run = formatDate(manifest.run);
    const grid = Number.isFinite(manifest.horizontal_resolution_km) ? `${manifest.horizontal_resolution_km} km reais` : 'resolução não verificada';
    els.runInfo.textContent = manifest.run ? `Inicialização: ${run} · grade: ${grid} · ${manifest.forecast_hours?.length || 0} tempos publicados` :
      'Nenhuma rodada WRF foi publicada ainda. O pacote não inclui dados simulados de demonstração.';
    if (els.resolution) els.resolution.textContent = manifest.resolution_verified ? `${manifest.horizontal_resolution_km} KM VERIFICADOS` : 'ALVO 2 KM · NÃO VERIFICADO';
    els.forecastSpan.textContent = `0–${manifest.forecast_length_hours ?? 48}H`;
    const count = products.filter(p => p.available).length;
    els.productCount.textContent = String(count);
    els.layersCount.textContent = String(count);
    const hours = Array.isArray(manifest.forecast_hours) ? manifest.forecast_hours : [];
    els.hour.disabled = hours.length === 0;
    els.hour.min = hours.length ? Math.min(...hours) : 0;
    els.hour.max = hours.length ? Math.max(...hours) : 48;
    if (hours.length) {
      selectedHour = Math.min(Math.max(selectedHour, Number(els.hour.min)), Number(els.hour.max));
      els.hour.value = String(selectedHour);
    }
    els.hourLabel.textContent = `F+${String(selectedHour).padStart(2, '0')}h`;
  }

  function renderFilters() {
    const oldGroup = els.group.value;
    const groups = [...new Set(products.map(p => p.group || 'Outros'))].sort((a, b) => a.localeCompare(b, 'pt-BR'));
    els.group.innerHTML = '<option value="all">Todas as categorias</option>';
    for (const group of groups) {
      const op = document.createElement('option');
      op.value = group; op.textContent = group; els.group.appendChild(op);
    }
    if (groups.includes(oldGroup)) els.group.value = oldGroup;
    renderProductOptions();
  }

  function renderProductOptions() {
    const group = els.group.value;
    const filtered = products.filter(p => group === 'all' || (p.group || 'Outros') === group);
    els.product.innerHTML = '';
    if (!filtered.length) {
      const option = document.createElement('option'); option.textContent = 'Nenhum produto nesta categoria';
      els.product.appendChild(option); els.product.disabled = true; activeProduct = null; return;
    }
    for (const p of filtered) {
      const option = document.createElement('option');
      option.value = p.id;
      option.textContent = p.available ? p.name : `${p.name} · indisponível nesta rodada`;
      option.disabled = !p.available;
      els.product.appendChild(option);
    }
    els.product.disabled = !filtered.some(p => p.available);
    const current = filtered.find(p => p.id === activeProduct && p.available);
    const first = current || filtered.find(p => p.available);
    if (first) {
      activeProduct = first.id;
      els.product.value = first.id;
    } else {
      activeProduct = null;
      els.desc.textContent = 'Os produtos desta categoria dependem de campos que não foram encontrados na rodada publicada.';
    }
    updateLayer();
  }

  function renderNotes() {
    const notes = Array.isArray(manifest.quality_notes) ? manifest.quality_notes : [];
    els.quality.innerHTML = '';
    if (!notes.length) {
      const p = document.createElement('p'); p.textContent = '2 km representa o espaçamento da grade WRF configurada pelo operador. A resolução do ICON de entrada é independente da resolução do WRF.'; els.quality.appendChild(p);
      return;
    }
    const ul = document.createElement('ul');
    for (const note of notes) { const li = document.createElement('li'); li.textContent = note; ul.appendChild(li); }
    els.quality.appendChild(ul);
  }

  function getSelectedProduct() {
    return products.find(p => p.id === activeProduct) || null;
  }

  function closestFrame(product, hour) {
    if (!product || !Array.isArray(product.frames) || !product.frames.length) return null;
    return product.frames.reduce((best, frame) => Math.abs(frame.hour - hour) < Math.abs(best.hour - hour) ? frame : best, product.frames[0]);
  }

  function addLegend(product, frame) {
    els.legend.innerHTML = '';
    const title = document.createElement('span'); title.className = 'legend-title'; title.textContent = `LEGENDA · ${product.unit || 'UNIDADE'}`;
    const bar = document.createElement('div'); bar.className = 'legend-bar';
    const range = document.createElement('div'); range.className = 'legend-range';
    const min = document.createElement('span'); min.textContent = frame?.min !== undefined ? String(frame.min) : '—';
    const max = document.createElement('span'); max.textContent = frame?.max !== undefined ? String(frame.max) : '—';
    range.append(min, max); els.legend.append(title, bar, range);
  }

  function updateLayer() {
    const product = getSelectedProduct();
    activeProduct = product ? product.id : activeProduct;
    if (overlay) { map.removeLayer(overlay); overlay = null; }
    if (!product) {
      els.desc.textContent = 'Selecione uma categoria com produtos publicados.';
      els.mapEmpty.style.display = 'flex';
      els.mapLayerStatus.textContent = 'SEM CAMADA';
      els.legend.innerHTML = '<span class="legend-title">LEGENDA</span><span>Sem produto selecionado</span>';
      return;
    }
    els.desc.textContent = product.description || 'Campo meteorológico processado da rodada WRF.';
    const frame = closestFrame(product, selectedHour);
    els.mapTitle.textContent = product.name;
    if (!frame) {
      els.mapEmpty.style.display = 'flex';
      els.mapLayerStatus.textContent = 'SEM DADOS';
      addLegend(product, null);
      return;
    }
    const url = frame.url.startsWith('http') ? frame.url : '/' + frame.url.replace(/^\//, '');
    const bounds = manifest.bounds || manifest.domain?.bounds;
    if (Array.isArray(bounds) && bounds.length === 4) {
      const [west, south, east, north] = bounds;
      overlay = L.imageOverlay(url, [[south, west], [north, east]], { opacity: 0.82, interactive: false });
      overlay.addTo(map);
      if (!map.__wrfBoundsSet) { map.fitBounds([[south, west], [north, east]], { padding: [8, 8] }); map.__wrfBoundsSet = true; }
      els.mapEmpty.style.display = 'none';
    } else {
      els.mapEmpty.style.display = 'flex';
    }
    selectedHour = Number(frame.hour);
    els.hour.value = String(selectedHour);
    els.hourLabel.textContent = `F+${String(selectedHour).padStart(2, '0')}h`;
    els.validTime.textContent = formatDate(frame.valid_time);
    els.mapLayerStatus.textContent = `F+${String(frame.hour).padStart(2, '0')}H · ${product.unit || 'MAPA'}`;
    addLegend(product, frame);
  }

  function updateTime() {
    selectedHour = Number(els.hour.value);
    els.hourLabel.textContent = `F+${String(selectedHour).padStart(2, '0')}h`;
    const p = getSelectedProduct();
    const frame = closestFrame(p, selectedHour);
    if (frame) els.validTime.textContent = formatDate(frame.valid_time);
    updateLayer();
  }

  function esc(s) { return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }

  function makeSkewT(levels) {
    const W = 820, H = 520, left = 58, top = 30, plotW = 550, plotH = 440;
    const minT = -60, maxT = 50;
    const xAt = (t, p) => left + ((t - minT) / (maxT - minT)) * plotW + 46 * Math.log(1000 / Math.max(100, p));
    const yAt = p => top + (Math.log(1050 / Math.max(100, p)) / Math.log(1050 / 100)) * plotH;
    let svg = `<svg id="skewt-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Diagrama Skew-T log-P">`;
    svg += `<text x="${left}" y="18" class="skew-title">WRF GIMET · SKEW-T LOG-P</text>`;
    const pressures = [1000, 925, 850, 700, 600, 500, 400, 300, 250, 200, 150, 100];
    for (const p of pressures) {
      const y = yAt(p);
      svg += `<line x1="${left}" y1="${y}" x2="${left + plotW + 55}" y2="${y}" class="skew-grid"/>`;
      svg += `<text x="${left - 9}" y="${y + 3}" text-anchor="end" class="skew-label">${p}</text>`;
    }
    for (let t = -60; t <= 50; t += 10) {
      const x1 = xAt(t, 1000), x2 = xAt(t, 100);
      svg += `<line x1="${x1}" y1="${yAt(1000)}" x2="${x2}" y2="${yAt(100)}" class="skew-isotherm"/>`;
      svg += `<text x="${x1}" y="${top + plotH + 18}" text-anchor="middle" class="skew-label">${t}°</text>`;
    }
    svg += `<line x1="${left}" y1="${top}" x2="${left}" y2="${top + plotH}" class="skew-grid"/>`;
    const makePath = key => {
      const points = levels.filter(l => Number.isFinite(l[key]) && l.pressure_hpa >= 100 && l.pressure_hpa <= 1050)
        .sort((a, b) => b.pressure_hpa - a.pressure_hpa);
      return points.map((l, i) => `${i ? 'L' : 'M'}${xAt(l[key], l.pressure_hpa).toFixed(1)},${yAt(l.pressure_hpa).toFixed(1)}`).join(' ');
    };
    svg += `<path d="${makePath('temperature_c')}" class="skew-temp"/>`;
    svg += `<path d="${makePath('dewpoint_c')}" class="skew-dew"/>`;
    svg += `<line x1="680" y1="42" x2="704" y2="42" class="skew-temp"/><text x="710" y="45" class="skew-label">T</text>`;
    svg += `<line x1="680" y1="60" x2="704" y2="60" class="skew-dew"/><text x="710" y="63" class="skew-label">Td</text>`;
    svg += `<text x="680" y="96" class="skew-title">VENTO</text>`;
    const windLevels = levels.filter(l => l.pressure_hpa <= 1000 && l.pressure_hpa >= 100 && Number.isFinite(l.wind_speed_ms));
    for (const l of windLevels) {
      const y = yAt(l.pressure_hpa), x = 700;
      const angle = (l.wind_direction_deg || 0) * Math.PI / 180;
      const len = Math.min(27, 8 + l.wind_speed_ms * 0.35);
      const dx = Math.sin(angle) * len, dy = -Math.cos(angle) * len;
      svg += `<circle cx="${x}" cy="${y}" r="2" fill="#d7e7f2"/><line x1="${x}" y1="${y}" x2="${x + dx}" y2="${y + dy}" class="skew-wind"/>`;
    }
    svg += `<text x="${left}" y="${H - 8}" class="skew-label">Temperatura (°C) · Pressão (hPa)</text>`;
    svg += '</svg>';
    return svg;
  }

  async function requestSounding(lat, lon) {
    els.soundingPanel.classList.add('open');
    els.soundingCaption.textContent = `Consultando ${lat.toFixed(3)}°, ${lon.toFixed(3)}° · F+${String(selectedHour).padStart(2, '0')}h…`;
    els.skew.innerHTML = '<div class="sounding-placeholder">Extraindo o perfil vertical do ponto mais próximo…</div>';
    els.soundingTable.innerHTML = '<p class="small-note">Consultando níveis do modelo…</p>';
    if (clickMarker) map.removeLayer(clickMarker);
    clickMarker = L.circleMarker([lat, lon], { radius: 6, color: '#4bd8ea', weight: 2, fillColor: '#4bd8ea', fillOpacity: .35 }).addTo(map);
    try {
      const url = `/api/sounding?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}&hour=${encodeURIComponent(selectedHour)}`;
      const response = await fetch(url, { cache: 'no-store' });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || `HTTP ${response.status}`);
      const levels = result.levels || [];
      if (!levels.length) throw new Error('O perfil não possui níveis válidos neste ponto.');
      els.soundingCaption.textContent = `Ponto solicitado ${lat.toFixed(3)}°, ${lon.toFixed(3)}° · grade WRF ${result.grid_point.lat.toFixed(3)}°, ${result.grid_point.lon.toFixed(3)}° · F+${String(selectedHour).padStart(2, '0')}h`;
      els.skew.innerHTML = makeSkewT(levels);
      const rows = levels.filter((l, i) => i % Math.max(1, Math.ceil(levels.length / 18)) === 0 || i === levels.length - 1);
      let table = '<table class="data-table"><thead><tr><th>hPa</th><th>Alt. km</th><th>T °C</th><th>Td °C</th><th>V m/s</th><th>Dir.</th></tr></thead><tbody>';
      for (const l of rows) table += `<tr><td>${l.pressure_hpa.toFixed(0)}</td><td>${(l.height_m / 1000).toFixed(2)}</td><td>${l.temperature_c.toFixed(1)}</td><td>${l.dewpoint_c.toFixed(1)}</td><td>${l.wind_speed_ms.toFixed(1)}</td><td>${l.wind_direction_deg.toFixed(0)}°</td></tr>`;
      table += '</tbody></table><p class="small-note">Perfil bruto amostrado na grade; não representa uma radiossonda observada. Fonte: campos tridimensionais do WRF.</p>';
      els.soundingTable.innerHTML = table;
      els.mapCoords.textContent = `Sondagem consultada: ${result.grid_point.lat.toFixed(3)}°, ${result.grid_point.lon.toFixed(3)}°`;
    } catch (err) {
      els.skew.innerHTML = `<div class="sounding-placeholder">Skew-T indisponível: ${esc(err.message)}</div>`;
      els.soundingTable.innerHTML = '<p class="small-note">Verifique se o script de pós-processamento publicou os perfis em soundings/latest/.</p>';
    }
  }

  els.group.addEventListener('change', renderProductOptions);
  els.product.addEventListener('change', () => { activeProduct = els.product.value; updateLayer(); });
  els.hour.addEventListener('input', updateTime);
  els.refresh.addEventListener('click', loadManifest);
  els.closeSounding.addEventListener('click', () => els.soundingPanel.classList.remove('open'));

  initMap();
  loadManifest();
})();
