-- Minimapa rysowana przez grę: fragment mapy toru (120 m za autem, 380 m przed nim) obrócony w kierunku jazdy.
-- Wygląd jak na stronie nakładek (overlay.js), ale pozycje aut są prosto z gry, w każdej klatce.
local M = {}

local BACK_M, AHEAD_M = 120, 380
local PAD, W = 8, 240                       -- okienko ma 256 × 256: margines i sama mapa
local OX, OY = PAD + W / 2, PAD + W * 0.74  -- miejsce auta
local Q = W * 0.68 / AHEAD_M                -- jednostek okienka na metr
local BLUE, GREEN, DARK_GREEN = rgbm.new('#3f74ff'), rgbm.new('#3dd68c'), rgbm.new('#06210f')
local YELLOW, LIGHT, DARK = rgbm.new('#ffc24d'), rgbm.new('#e8f2ff'), rgbm.new('#04121f')
local ROAD, AXIS, MUTED = rgbm.new('#4a5568'), rgbm(0.91, 0.92, 0.93, 0.55), rgbm.new('#a9b2bf')
local PANEL, TINT = rgbm(8 / 255, 12 / 255, 18 / 255, 0.88), rgbm(1, 1, 1, 0.9)
local TEXT, BOLD, DIGITS = 'Segoe UI:@System', 'Segoe UI:@System;Weight=Bold', 'Bahnschrift:@System;Weight=Bold'

local ref, pit, path, rivals
local map                -- {file, x, z, scale} z folderu toru; false = tor bez mapy
local hx, hz, last       -- wygładzony kierunek jazdy

local function load()
  local folder = ac.getFolder(ac.FolderID.ContentTracks) .. '/' .. ac.getTrackFullID('/')
  local ini = ac.INIConfig.load(folder .. '/data/map.ini')
  local scale = ini:get('PARAMETERS', 'SCALE_FACTOR', 0)
  if scale <= 0 or not io.fileExists(folder .. '/map.png') then return false end
  return { file = folder .. '/map.png', scale = scale, x = ini:get('PARAMETERS', 'X_OFFSET', 0), z = ini:get('PARAMETERS', 'Z_OFFSET', 0) }
end

-- reference: wzorzec (numery zakrętów), lane: aleja serwisowa, call: wezwanie do boksu, show: czy pokazywać innych kierowców.
function M.set(reference, lane, call, show)
  ref, pit, rivals = reference, call and call.active and call or nil, show
  path = pit and lane or nil
end

local function heading(car, now)
  local vx, vz = car.velocity.x, car.velocity.z
  local v = math.sqrt(vx * vx + vz * vz)
  if not hx then hx, hz = car.look.x, car.look.z end
  if v > 1 then
    local part = 1 - math.exp(-8.6 * math.min(0.5, now - (last or now)))
    hx, hz = hx + (vx / v - hx) * part, hz + (vz / v - hz) * part
    local n = math.max(1e-6, math.sqrt(hx * hx + hz * hz))
    hx, hz = hx / n, hz / n
  end
  last = now
  return -math.pi / 2 - math.atan2(hz, hx)
end

local function inside(x, y, margin)
  return x >= PAD + margin and x <= PAD + W - margin and y >= PAD + margin and y <= PAD + W - margin
end

local function mark(at, k, text, x, y, name)
  if not inside(x, y, 0) then return end
  ui.drawCircleFilled(at(x, y), 5 * k, YELLOW, 16)
  ui.drawRectFilled(at(x + 8, y - 8), at(x + 52, y + 8), PANEL)
  text(name, BOLD, 10, x + 8, y - 7, 44, YELLOW, ui.Alignment.Center)
end

-- Przerywana linia alei serwisowej (8 kreska, 6 przerwa).
local function dashed(at, k, place)
  local run, px, py = 0, place(path.x[path.from], path.z[path.from])
  for i = path.from + 1, #path.x do
    local x, y = place(path.x[i], path.z[i])
    local dx, dy = x - px, y - py
    local length, done = math.sqrt(dx * dx + dy * dy), 0
    if length > 0 and (inside(x, y, -40) or inside(px, py, -40)) then
      while done < length do
        local phase = run % 14
        local step = math.min(length - done, (phase < 8 and 8 or 14) - phase + 0.001)
        if phase < 8 then
          local a, b = done / length, (done + step) / length
          ui.drawLine(at(px + dx * a, py + dy * a), at(px + dx * b, py + dy * b), YELLOW, 4 * k)
        end
        run, done = run + step, done + step
      end
    end
    px, py = x, y
  end
end

local function road(at, k, place, car)
  local n = #ref.x
  local first = math.floor(car.splinePosition * n)
  local step = math.max(0.5, (ref.len_m or n) / n)
  for _, line in ipairs({ { ROAD, 12, -math.round(BACK_M / step) }, { AXIS, 1.5, 0 } }) do
    for i = line[3], math.round(AHEAD_M / step) do
      local j = (first + i) % n + 1
      ui.pathLineTo(at(place(ref.x[j], ref.z[j])))
    end
    ui.pathStroke(line[1], false, line[2] * k)
  end
end

-- at(x, y): punkt okienka na ekranie, k: skala, text: rysowanie napisu (hud.lua).
function M.draw(at, k, text)
  local car = ac.getCar(0)
  if map == nil then map = load() end
  local rot = heading(car, os.clock())
  local cs, sn, cx, cz = math.cos(rot), math.sin(rot), car.position.x, car.position.z
  local function place(x, z)
    local dx, dz = (x - cx) * Q, (z - cz) * Q
    return OX + dx * cs - dz * sn, OY + dx * sn + dz * cs
  end
  local size = map and ui.imageSize(map.file)
  local ready = size and size.x > 0
  if not ready and not ref then
    if map == false then
      text('Mapa pojawi się po', TEXT, 13, PAD, 106, W, MUTED, ui.Alignment.Center)
      text('pierwszym pełnym okrążeniu', TEXT, 13, PAD, 124, W, MUTED, ui.Alignment.Center)
    end
    return
  end
  ui.pushClipRect(at(PAD, PAD), at(PAD + W, PAD + W))
  if ready then
    local function corner(u, v) return at(place(u * map.scale - map.x, v * map.scale - map.z)) end
    ui.drawImageQuad(map.file, corner(0, 0), corner(size.x, 0), corner(size.x, size.y), corner(0, size.y), TINT)
  else
    road(at, k, place, car)
  end
  if ref then
    for _, c in ipairs(ref.corners or {}) do
      local i = math.round(c.s * #ref.x) % #ref.x + 1
      local x, y = place(ref.x[i], ref.z[i])
      if inside(x, y, 8) then
        ui.drawCircleFilled(at(x, y), 10 * k, BLUE, 24)
        text(tostring(c.n), DIGITS, 12, x - 10, y - 7.5, 20, rgbm.colors.white, ui.Alignment.Center)
      end
    end
  end
  if path then
    dashed(at, k, place)
    local x, y = place(path.x[path.from], path.z[path.from])
    mark(at, k, text, x, y, 'WJAZD')
    if pit.box then
      x, y = place(pit.box[1], pit.box[2])
      mark(at, k, text, x, y, 'BOKS')
    end
  end
  if rivals then
    for i = 1, ac.getSim().carsCount - 1 do
      local other = ac.getCar(i)
      if other and other.isConnected and not other.isHidingLabels then
        -- Kierowca poza kadrem: kropka przy krawędzi w jego kierunku.
        local x, y = place(other.position.x, other.position.z)
        x, y = math.max(PAD + 7, math.min(PAD + W - 7, x)), math.max(PAD + 7, math.min(PAD + W - 7, y))
        ui.drawCircleFilled(at(x, y), 7 * k, DARK, 20)
        ui.drawCircleFilled(at(x, y), 5 * k, LIGHT, 20)
        text((ac.getDriverName(i) or ''):match('^%S*'), BOLD, 10, x - 40, y - 21, 80, LIGHT, ui.Alignment.Center)
      end
    end
  end
  for _, part in ipairs({ { 1.2, DARK_GREEN }, { 1, GREEN } }) do   -- strzałka auta z ciemną obwódką
    local s = part[1]
    local top, middle = at(OX, OY - 11 * s), at(OX, OY + 4 * s)
    ui.drawTriangleFilled(top, at(OX + 8 * s, OY + 8 * s), middle, part[2])
    ui.drawTriangleFilled(top, middle, at(OX - 8 * s, OY + 8 * s), part[2])
  end
  ui.popClipRect()
end

return M
