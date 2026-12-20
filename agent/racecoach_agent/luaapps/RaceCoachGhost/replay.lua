-- Odtwarzanie zapisanego przejazdu w grze: auto samo jedzie po trasie kursanta. Kamery jak w jeździe (kokpit, maska,
-- zderzak, za autem), przy torze i film; zmienia je klawisz C albo instruktor w panelu (overlay.json: replay).
-- Dane zapisuje agent (apps/python/RaceCoach/replay.json); własne auto stoi w boksie i nie bierze udziału.

local carmodel = require('carmodel')
local M = { active = false, status = '' }

local data, model, sound, camera
local clock, speed, paused, mode, shot, shotTime = 0, 1, false, 'cockpit', 1, 0
local path, index, lastPos, smoothLook, freeEye = nil, 1, nil, nil, nil
local lastLook = nil
local ORDER = { 'cockpit', 'bonnet', 'bumper', 'chase', 'track', 'air', 'film' }
local NAMES = { cockpit = 'Kokpit', bonnet = 'Maska', bumper = 'Zderzak', chase = 'Za autem', track = 'Przy torze', air = 'Z powietrza', film = 'Film' }
local FILM = { { 'track', 14 }, { 'chase', 7 }, { 'track', 14 }, { 'air', 8 }, { 'track', 14 }, { 'bonnet', 6 } }   -- kamera, sekundy
local mounts = {}          -- kamery przymocowane do auta: miejsce względem modelu
local wanted = nil         -- ostatnie polecenie instruktora {view, id}
local cameras, steerRatio, steerLock = nil, 12, 450

local function loadCameras()
  local result = {}
  local ok = pcall(function ()
    for _, section in ac.INIConfig.trackData('cameras.ini'):iterate('CAMERA') do
      local ini = ac.INIConfig.trackData('cameras.ini')
      local from, to = ini:get(section, 'IN_POINT', -1), ini:get(section, 'OUT_POINT', -1)
      if from >= 0 and to >= 0 then
        result[#result + 1] = { pos = ini:get(section, 'POSITION', vec3()), from = from, to = to }
      end
    end
  end)
  return ok and #result > 0 and result or nil
end

-- Miejsca kamer z plików auta (GRAPHICS w car.ini). Liczone od środka ciężkości, a model stoi niżej o GRAPHICS_OFFSET.
local function loadMounts(ini)
  local car = ac.getCar(0)
  local offset = car and car.graphicsOffset or vec3()
  -- Oczy kierowcy gra podaje już względem modelu, razem z ustawieniem fotela.
  local eyes = car and car.driverEyesPosition or vec3()
  if eyes:length() < 0.1 then eyes = ini:get('GRAPHICS', 'DRIVEREYES', vec3(0.35, 0.6, 0)) - offset end
  mounts = {
    cockpit = eyes:clone(),
    bonnet = ini:get('GRAPHICS', 'BONNET_CAMERA_POS', vec3(0, 0.75, 0.5)) - offset,
    bumper = ini:get('GRAPHICS', 'BUMPER_CAMERA_POS', vec3(0, 0.1, 1.9)) - offset,
  }
end

-- Kamera wybrana w panelu. Każde polecenie działa raz, więc klawisz C dalej może ją zmienić.
function M.view(order)
  if not order or not order.id or wanted and wanted.id == order.id then return end
  wanted = order
  if NAMES[order.view] then mode, shot, shotTime, freeEye, smoothLook = order.view, 1, 0, nil, nil end
end

function M.start(replay)
  M.stop()
  data, clock, paused, index, lastPos, shot, shotTime, mode, speed = replay, replay.t[1] + (replay['from'] or 0), false, 1, nil, 1, 0, 'cockpit', 1
  if wanted and os.time() - wanted.id < 120 and NAMES[wanted.view] then mode = wanted.view end
  local lift = carmodel.recordedOffset(data.x, data.y, data.z)
  for i = 1, #data.y do data.y[i] = data.y[i] - lift end
  path = carmodel.path(data.t, data.x, data.z, data.y)
  model = carmodel.create('REPLAY', 'full')
  cameras = loadCameras()
  local controls = ac.INIConfig.carData(0, 'car.ini')
  loadMounts(controls)
  steerRatio = math.abs(controls:get('CONTROLS', 'STEER_RATIO', 12))
  steerLock = controls:get('CONTROLS', 'STEER_LOCK', 450)
  local ok, event = pcall(ac.AudioEvent, '/cars/' .. ac.getCarID(0) .. '/engine_ext', true)
  sound = ok and event or nil
  if sound then sound.volume, sound.cameraInteriorMultiplier = 1, 1 end
  -- Własne auto stoi w boksie i mogłoby wejść w kadr.
  ac.findNodes('carRoot:0'):setVisible(false)
  M.active, M.status = true, 'wczytywanie'
end

function M.stop()
  if camera then camera:dispose() end
  if sound then sound:stop() sound:dispose() end
  if model then model.dispose() end
  if M.active then ac.findNodes('carRoot:0'):setVisible(true) end
  camera, sound, model, data, M.active, M.status = nil, nil, nil, nil, false, ''
end

local function seek(t)
  clock = math.clamp(t, data.t[1], data.t[#data.t])
  index, lastPos = 1, nil
end

-- Stan auta w chwili t: pozycja gładką krzywą przez próbki, reszta liniowo.
local function sample(t)
  local pos, normal, i, j, f = path(t)
  local span = data.t[j] - data.t[i]
  -- Przerwa w zapisie albo powrót do boksu: bez przeciągania auta przez pół toru.
  if (data.x[j] - data.x[i]) ^ 2 + (data.z[j] - data.z[i]) ^ 2 > (15 + 100 * span) ^ 2 then
    pos, j, f = vec3(data.x[i], data.y[i], data.z[i]), i, 0
  end
  index = i
  local function line(key) local v = data[key] return v and v[i] + (v[j] - v[i]) * f end
  local function angle(key)
    local v = data[key]
    return v and v[i] + ((v[j] - v[i] + math.pi) % (2 * math.pi) - math.pi) * f
  end
  local from, to = path(math.max(data.t[1], t - 0.06)), path(math.min(data.t[#data.t], t + 0.06))
  return { pos = pos, normal = normal:normalize(), heading = angle('h'), pitch = angle('p'), roll = angle('r'), way = to - from,
    speed = line('v'), steer = line('s'), gas = line('g'), brake = line('b'),
    gear = data.gear[i], rpm = line('rpm'), lap = data.lap[i], progress = data.q[i] }
end

local function trackside(progress, pos)
  if cameras then
    for _, c in ipairs(cameras) do
      local inside
      if c.from <= c.to then inside = progress >= c.from and progress < c.to else inside = progress >= c.from or progress < c.to end
      if inside then return c.pos end
    end
  end
  -- Tor bez własnych kamer: punkt obok trasy, zmieniany co ok. 150 m.
  if not freeEye or freeEye.pos:distance(pos) > 110 then
    local n = math.min(#data.t, index + 60)
    local ahead = vec3(data.x[n], data.y[n], data.z[n])
    local dir = (ahead - pos):normalize()
    freeEye = { pos = ahead + vec3(-dir.z, 0, dir.x) * 9 + vec3(0, 2.2, 0) }
  end
  return freeEye.pos
end

local function aim(view, state, look, carUp, dt)
  local mount = mounts[view]
  if mount then
    -- Kamera przymocowana do auta widzi jego przechyły i poślizgi tak jak kierowca.
    local side = carUp:clone():cross(look):normalize()
    camera.transform.position = state.pos + side * mount.x + carUp * mount.y + look * mount.z
    camera.transform.look, camera.transform.up, camera.fov = look, carUp, math.clamp(ac.getSim().firstPersonCameraFOV, 30, 90)
    return
  end
  local pos, up = state.pos, vec3(0, 1, 0)
  smoothLook = smoothLook and math.lerp(smoothLook, look, math.min(1, dt * 5)) or look:clone()
  local eye, target, fov = nil, pos + vec3(0, 0.6, 0), 50
  if view == 'track' then
    eye = trackside(state.progress, pos)
    fov = math.clamp(math.deg(2 * math.atan(5.5 / math.max(8, eye:distance(pos)))), 5, 55)
  elseif view == 'chase' then
    eye = pos - smoothLook * 6.2 + vec3(0, 1.9, 0)
    target = pos + look * 4 + vec3(0, 0.7, 0)
  else
    eye, fov = pos - smoothLook * 22 + vec3(-smoothLook.z * 9, 16, smoothLook.x * 9), 38
  end
  camera.transform.position, camera.transform.look, camera.transform.up, camera.fov = eye, target - eye, up, fov
end

local function keys()
  local function pressed(key) return ui.keyboardButtonPressed(key, false) end
  if pressed(ui.KeyIndex.Space) then paused = not paused end
  if pressed(ui.KeyIndex.Left) then seek(clock - 5) end
  if pressed(ui.KeyIndex.Right) then seek(clock + 5) end
  if pressed(ui.KeyIndex.Up) then speed = math.min(4, speed * 2) end
  if pressed(ui.KeyIndex.Down) then speed = math.max(0.25, speed / 2) end
  if pressed(ui.KeyIndex.C) then mode = ORDER[table.indexOf(ORDER, mode) % #ORDER + 1] end
end

function M.update(dt)
  if not M.active then return end
  local sim = ac.getSim()
  if sim.isInMainMenu then ac.tryToStart(true) end
  if model.failed then M.status = 'błąd: ' .. model.failed return end
  if not model.ready then return end
  if not camera or not camera:active() then camera = ac.grabCamera('RaceCoach: odtwarzanie przejazdu') end
  keys()
  if not paused then clock = clock + dt * speed end
  local last = data.t[#data.t]
  if clock >= last then seek(data.t[1]) end   -- od nowa, aż ktoś zakończy odtwarzanie
  local state = sample(clock)
  local pos, look, up = state.pos, state.way, state.normal
  if state.heading then
    -- Ułożenie auta zapisane z gry: widać poślizgi, nurkowanie i przechyły.
    local cp = math.cos(state.pitch)
    look = vec3(-math.sin(state.heading) * cp, math.sin(state.pitch), math.cos(state.heading) * cp)
    local right = vec3(-look.z, 0, look.x):normalize()
    up = right:clone():cross(look):normalize() * math.cos(state.roll) - right * math.sin(state.roll)
  elseif look:length() < 0.1 then
    look = lastLook or vec3(0, 0, 1)
  end
  look:normalize()
  lastLook = look:clone()
  local moved = lastPos and pos:distance(lastPos) or 0
  if moved > 20 then moved = 0 smoothLook = nil end
  lastPos = pos:clone()
  model.show(true)
  model.place(pos, look, up, moved, -state.steer * math.rad(steerLock) / steerRatio)
  model.steer(state.steer * math.rad(steerLock))
  state.pos = pos
  if sound and sound:isValid() then
    sound:setPosition(pos, look, up, look * (state.speed / 3.6))
    sound:setParam('rpms', state.rpm) sound:setParam('throttle', state.gas)
    sound:resumeIf(not paused)
  end
  local view = mode
  if mode == 'film' then
    shotTime = shotTime + (paused and 0 or dt)
    if shotTime > FILM[shot][2] then shot, shotTime, freeEye = shot % #FILM + 1, 0, nil end
    view = FILM[shot][1]
  end
  model.interior(view == 'cockpit')
  if camera then aim(view, state, look, up, dt) end
  M.state, M.status = state, paused and 'pauza' or 'odtwarzanie'
end

local function clockText(t)
  return string.format('%d:%04.1f', math.floor(t / 60), t % 60)
end

-- Pasek na dole ekranu zamiast interfejsu gry.
function M.hud()
  if not M.active then return false end
  local size = ui.windowSize()
  local y = size.y - 84
  ui.drawRectFilled(vec2(0, y), size, rgbm(0.031, 0.047, 0.071, 0.82))
  if not M.state then
    ui.dwriteDrawText('RaceCoach: ' .. (M.status ~= '' and M.status or 'wczytywanie') .. '…', 22, vec2(24, y + 24), rgbm.colors.white)
    return true
  end
  local s, from, last = M.state, data.t[1], data.t[#data.t]
  ui.dwriteDrawText((data.driver or 'Kursant') .. '  ·  okrążenie ' .. (s.lap + 1), 20, vec2(24, y + 12), rgbm.colors.white)
  ui.dwriteDrawText(string.format('%s / %s   %s%s', clockText(clock - from), clockText(last - from), NAMES[mode],
    speed ~= 1 and string.format('   ×%g', speed) or ''), 15, vec2(24, y + 42), rgbm(0.66, 0.7, 0.75, 1))
  local gear = s.gear < 0 and 'R' or s.gear == 0 and 'N' or tostring(s.gear)
  ui.dwriteDrawText(string.format('%d km/h', s.speed), 26, vec2(size.x / 2 - 120, y + 18), rgbm.colors.white)
  ui.dwriteDrawText(gear, 34, vec2(size.x / 2 + 20, y + 12), rgbm(0.49, 0.64, 1, 1))
  local bar = size.x / 2 + 70
  ui.drawRectFilled(vec2(bar, y + 22), vec2(bar + 140 * s.gas, y + 32), rgbm(0.24, 0.84, 0.55, 1))
  ui.drawRectFilled(vec2(bar, y + 38), vec2(bar + 140 * s.brake, y + 48), rgbm(0.96, 0.16, 0.24, 1))
  ui.dwriteDrawText('spacja pauza · ←→ 5 s · ↑↓ tempo · C kamera', 14, vec2(size.x - 330, y + 32), rgbm(0.66, 0.7, 0.75, 1))
  ui.drawRectFilled(vec2(0, size.y - 4), vec2(size.x * (clock - from) / math.max(0.1, last - from), size.y), rgbm(0.06, 0.31, 0.96, 1))
  return true
end

return M
