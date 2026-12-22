-- RaceCoach Ghost: duch najlepszego przejazdu, droga do boksu, odtwarzanie przejazdów, przyciski sesji i zapis kontaktów (Lua CSP).
--
-- Agent RaceCoach zapisuje w apps/python/RaceCoach pliki reference.json (przebieg wzorca: czas, x, z w 500
-- punktach toru), overlay.json (m.in. "ghost": włączony/wyłączony w sesji), pitlane.json i replay.json.
-- Kontakty z innym autem albo z barierą trafiają przez pamięć współdzieloną do agenta (incydenty).

local carmodel = require('carmodel')
local pitguide = require('pitguide')
local replay = require('replay')
local session = require('session')
local drill = require('drill')
local hud = require('hud')
local minimap = require('minimap')

local base = ac.getFolder(ac.FolderID.ACAppsPython) .. '/RaceCoach/'
session.init(base, function () return replay.active end)
local ref, refId, enabled = nil, nil, true
local reloadTimer = 0
-- Wezwanie do boksu: linia alei z pitlane.json (agent, z ai/pit_lane.ai toru) i stan wezwania z overlay.json.
local pit, pitId, pitStatus = nil, nil, nil
local ghost, replayId = nil, nil

local function readJson(name)
  local raw = io.load(base .. name, nil)
  if not raw then return nil end
  local ok, data = pcall(JSON.parse, raw)
  return ok and data or nil
end

-- Po obsłudze w boksie gra wraca do menu; kursant już siedzi w aucie, więc naciskamy „Jedź” za niego.
local enterId, enterUntil = nil, 0
-- Na serwerze gra nie pozwala aplikacjom zmieniać kar; może to zrobić skrypt wysłany przez AssettoServer.
local okControl, control = pcall(ac.writeMemoryMappedFile, 'AcTools.CSP.Limited.RaceCoachControl', [[
  int heartbeat; int request; int done;
]])
if not okControl then control = nil end
local clearId = nil         -- ostatnie polecenie zdjęcia kary nałożonej przez grę

local function reload()
  local overlay = readJson('overlay.json') or {}
  if overlay.enter_car and overlay.enter_car ~= enterId then
    enterId = overlay.enter_car
    -- Stary znacznik (z poprzedniej obsługi) nie może ruszyć auta przy kolejnym starcie gry.
    if os.time() - enterId < 30 then enterUntil = os.clock() + 10 end
  end
  enabled = overlay.ghost ~= false
  session.set(overlay.ride or nil)
  replay.view(overlay.replay or nil)
  if overlay.clear_penalty and overlay.clear_penalty ~= clearId then
    clearId = overlay.clear_penalty
    -- Stare polecenie (np. po ponownym wczytaniu gry) nie może zdjąć nowej kary.
    if os.time() - clearId < 30 then
      if physics.allowed() then
        pcall(physics.setCarPenalty, ac.PenaltyType.MandatoryPits, 0)
      elseif control then
        control.request = control.request + 1      -- na serwerze robi to skrypt od AssettoServer (race_control.lua)
      end
    end
  end
  drill.set(overlay.drill or nil)
  hud.set(overlay.layout or nil)
  pitStatus = overlay.pit and overlay.pit.active and overlay.pit.status or nil
  local lane = readJson('pitlane.json')
  if not lane or lane.none or not lane.x then
    if pit then pitguide.set(nil) end
    pit, pitId = nil, nil
  elseif lane.id ~= pitId then
    pit, pitId = lane, lane.id
    pitguide.set(lane)
  end
  local data = readJson('reference.json')
  if not data or data.none or not data.t or not data.x then
    ref, refId = nil, nil
  elseif data.id ~= refId then
    ref, refId = data, data.id
  end
  if pit and not pit.from then pit.from = math.max(1, math.min(#pit.x, pit.entry_index or 1)) end
  minimap.set(ref, pit, overlay.pit or nil, overlay.show_rivals)
  -- Sprawdzamy tylko znacznik: sam zapis przejazdu ma kilka MB i jest czytany raz.
  local order = readJson('replay_id.json')
  if not order or order.none then
    if replay.active then replay.stop() end
    replayId = nil
  elseif order.id ~= replayId then
    replayId = order.id
    local recorded = readJson('replay.json')
    if recorded and recorded.t and #recorded.t > 10 then replay.start(recorded) end
  end
end

-- Trasa ducha: wzorzec zagęszczony do punktów co ok. 4 m (na długich torach 500 punktów to co 40 m).
local function ghostPath()
  local raw = carmodel.path(ref.t, ref.x, ref.z, nil, function () return 0 end)
  local n = #ref.t
  local count = math.min(6000, math.max(n, math.ceil((ref.len_m or 2500) / 4)))
  local t, x, z = {}, {}, {}
  for k = 1, count do
    local at = 1 + (n - 1) * (k - 1) / (count - 1)
    local i = math.min(n - 1, math.floor(at))
    local time = ref.t[i] + (ref.t[i + 1] - ref.t[i]) * (at - i)
    if #t == 0 or time > t[#t] then
      local pos = raw(time)
      t[#t + 1], x[#x + 1], z[#z + 1] = time, pos.x, pos.z
    end
  end
  local spline = ac.hasTrackSpline()
  return carmodel.path(t, x, z, nil, function (i)
    return spline and ac.trackProgressToWorldCoordinate((i - 1) / #t).y or ac.getCar(0).position.y
  end), t[1], t[#t]
end

-- Krycie z daleka i odległości (m), na których duch znika: im bliżej kamery albo własnego auta, tym bardziej przezroczysty,
-- a przed zetknięciem się aut nie ma go wcale – nie zasłania toru i nie da się wjechać do środka.
local OPACITY, FADE_FROM, FADE_TO = 0.3, 22, 6
local ghostLast, ghostTime, path, pathFrom, pathTo, pathId = nil, nil, nil, 0, 0, nil

-- Duch: model tego samego auta, półprzezroczysty, tam gdzie wzorzec był w tej samej chwili okrążenia.
local function updateGhost(car, dt)
  local on = enabled and ref and car and not pitStatus and not car.isInPitlane and not replay.active
    and #ref.t > 3 and car.lapTimeMs > 0 and car.lapTimeMs < (ref.time_ms or 0)
  if not on then
    if ghost then ghost.show(false) end
    ghostLast, ghostTime = nil, nil
    return
  end
  ghost = ghost or carmodel.create('GHOST', 'ghost')
  if pathId ~= refId then
    path, pathFrom, pathTo = ghostPath()
    pathId, ghostLast = refId, nil
  end
  -- Czas okrążenia z gry zmienia się skokami, więc duch ma własny zegar i tylko łagodnie go koryguje.
  ghostTime = ghostTime and ghostTime + dt * 1000 or car.lapTimeMs
  local drift = car.lapTimeMs - ghostTime
  ghostTime = math.abs(drift) > 200 and car.lapTimeMs or ghostTime + drift * math.min(1, dt * 2)
  local time = math.clamp(ghostTime, pathFrom + 40, pathTo - 40)
  local behind, ahead = path(time - 40), path(time + 40)
  local pos, up = path(time)
  local look = ahead - behind
  if look:length() < 0.02 then return end
  local moved = ghostLast and pos:distance(ghostLast) or 0
  ghostLast = pos:clone()
  ghost.place(pos, look:normalize(), up:normalize(), moved < 20 and moved or 0, 0)
  ghost.show(true)
end

local function drawGhost(car)
  if not ghost or not ghost.visible or not ghostLast or not car then return end
  local near = math.min(ghostLast:distance(car.position), ghostLast:distance(ac.getSim().cameraPosition))
  ghost.draw(OPACITY * math.saturate((near - FADE_TO) / (FADE_FROM - FADE_TO)))
end

render.on('main.root.transparent', function ()
  local car = ac.getCar(0)
  if pitStatus and pit and car and not replay.active then pitguide.draw(car, pitStatus) end
  drawGhost(car)
end)

local hudFailed = false
ui.onExclusiveHUD(function (mode)
  -- Nakładki najpierw, pod oknami gry i pytaniami RaceCoach. Błąd rysowania oddaje je z powrotem oknu nad grą.
  if not hudFailed and mode ~= 'replay' and not replay.active then
    local drawn, err = pcall(hud.draw)
    if not drawn then
      hudFailed = true
      ac.log('RaceCoach: nakładki w grze wyłączone: ' .. tostring(err))
    end
  end
  return replay.hud() or drill.hud() or session.hud() or nil
end)

-- Kontakty: pierścień 8 ostatnich zdarzeń; agent odczytuje nowe po liczniku.
-- CSP zgłasza kolizję także na tarkach, trawie i żwirze – kind 2 to tylko kandydat na kontakt z barierą.
-- Agent (contacts.py) uznaje go dopiero przy wyraźnym uderzeniu (uszkodzenia, przeciążenie, nagły spadek
-- prędkości bez hamowania) i łączy powtórzenia z jednego uderzenia.
local okEvents, events = pcall(ac.writeMemoryMappedFile, 'AcTools.CSP.Limited.RaceCoachEvents', [[
  int version; int counter; int kind[8]; float x[8]; float z[8]; float speed[8]; float progress[8]; int lap[8]; int other[8];
  char name[8][48]; int penaltyType; int penaltyParam; int penaltyLift;
]])
if not okEvents then
  ac.log('RaceCoach: brak kanału zdarzeń: ' .. tostring(events))
  events = nil
end

local function putString(target, size, text)
  text = tostring(text or '')
  local n = math.min(#text, size - 1)
  for j = 1, n do target[j - 1] = text:byte(j) end
  target[n] = 0
end

-- Zdarzenie dla agenta: 1 = kontakt z autem, 2 = tor/bariera, 3 = tarka, 4 = ruszenie przed startem wyścigu.
local function addEvent(car, kind, other, name)
  local slot = events.counter % 8
  events.kind[slot] = kind
  events.x[slot], events.z[slot] = car.position.x, car.position.z
  events.speed[slot], events.progress[slot] = car.speedKmh, car.splinePosition
  events.lap[slot], events.other[slot] = car.lapCount, other or 0
  putString(events.name[slot], 48, name)
  events.counter = events.counter + 1
end

-- Kierowca najbliższego auta: CSP podaje tylko, że kontakt był z jakimś autem, a nie z którym.
local function nearestDriver(car)
  local best, name = 12, ''
  for i = 1, ac.getSim().carsCount - 1 do
    local other = ac.getCar(i)
    if other and other.isConnected then
      local distance = other.position:distance(car.position)
      if distance < best then best, name = distance, ac.getDriverName(i) or '' end
    end
  end
  return name
end

if events then
  events.version = 3
  ac.onCarCollision(0, function ()
    local car = ac.getCar(0)
    if not car then return end
    local hit = car.collidedWith ~= 0
    local ok, name = false, ''
    if hit then ok, name = pcall(nearestDriver, car) end
    addEvent(car, hit and 1 or 2, car.collidedWith, ok and name or '')
  end)
end

-- Mieszanki opon załadowanego auta dla agenta RaceCoach (lista w panelu instruktora i automatyczna zmiana
-- w boksie). Indeks = numer mieszanki w setupie ([TYRES] VALUE), od 0. Układ zgodny z agentem
-- (racecoach_agent/live_car.py: GameCompounds).
local okCar, carInfo = pcall(ac.writeMemoryMappedFile, 'AcTools.CSP.Limited.RaceCoachCar', [[
  int version; int count; int current; char shortName[16][16]; char longName[16][48];
]])
if not okCar then
  ac.log('RaceCoach: brak kanału mieszanek: ' .. tostring(carInfo))
  carInfo = nil
end

local function exportCompounds()
  if not carInfo then return end
  local car = ac.getCar(0)
  if not car then return end
  local count, seen = 0, {}
  for i = 0, 15 do
    local okShort, short = pcall(ac.getTyresName, 0, i)
    -- Poza zakresem funkcja zwraca pusty tekst albo bieżącą mieszankę – powtórka kończy listę.
    if not okShort or type(short) ~= 'string' or short == '' or seen[short] then break end
    local okLong, long = pcall(ac.getTyresLongName, 0, i, false)
    if not okLong or type(long) ~= 'string' or long == '' then long = short end
    seen[short] = true
    putString(carInfo.shortName[i], 16, short)
    putString(carInfo.longName[i], 48, long)
    count = i + 1
  end
  carInfo.count = count
  carInfo.current = tonumber(car.compoundIndex) or -1
  carInfo.version = 1
end

-- Ustawienia, które udostępnia to auto (menu setupu): agent pokazuje je w panelu i zmienia przy postoju w boksie.
local setupId = nil

local function exportSetup()
  local items = {}
  for _, s in ipairs(ac.getSetupSpinners() or {}) do
    items[#items + 1] = { name = s.name, label = s.label, min = s.min, max = s.max, step = s.step, value = s.value,
      mult = s.displayMultiplier, units = s.units, items = s.items, readonly = s.readOnly }
  end
  if #items == 0 then return end
  local text = JSON.stringify({ car = ac.getCarID(0), items = items })
  if text ~= setupId and io.save(base .. 'setup.json', text) then setupId = text end
end

-- Najazd na tarkę: nawierzchnia toru, która trzęsie kierownicą. Jeden zapis na jeden najazd.
local onKerb = false

local function watchKerbs()
  local car = ac.getCar(0)
  if not events or not car or car.isInPitlane then return end
  local now = false
  for i = 0, 3 do
    local wheel = car.wheels[i]
    if wheel.surfaceValidTrack and wheel.surfaceVibrationGain > 0 then now = true end
  end
  if now and not onKerb and car.speedKmh > 20 then addEvent(car, 3) end
  onKerb = now
end

-- Falstart: auto ruszyło na polach, zanim gra dała start wyścigu. Jeden zapis na wyścig.
local jumped = false

local function watchStart()
  local sim, car = ac.getSim(), ac.getCar(0)
  if not events or not car then return end
  if sim.raceSessionType ~= ac.SessionType.Race or sim.isSessionStarted then jumped = false return end
  if jumped or sim.isInMainMenu or sim.timeToSessionStart <= 0 or car.isInPitlane then return end
  if car.speedKmh > 3 then
    jumped = true
    addEvent(car, 4)
  end
end

-- Kara nałożona przez samą grę (np. przejazd przez aleję za falstart); 0 = brak. penaltyLift: czy da się ją zdjąć.
local seen, seenAt = nil, -10
local function watchPenalty()
  local car = ac.getCar(0)
  if control and control.heartbeat ~= seen then
    if seen then seenAt = os.clock() end
    seen = control.heartbeat
  end
  if not events or not car then return end
  local kind, param = tonumber(car.currentPenaltyType) or 0, tonumber(car.currentPenaltyParameter) or 0
  -- Po zdjęciu kary zostaje jej rodzaj z zerem okrążeń, ale gra nie pokazuje już flagi.
  if param == 0 and kind <= 2 and ac.getSim().raceFlagType ~= ac.FlagType.ReturnToPits then kind = 0 end
  events.penaltyType, events.penaltyParam = kind, param
  events.penaltyLift = (physics.allowed() or os.clock() - seenAt < 2) and 1 or 0
end

local compoundsTimer = 0

function script.update(dt)
  updateGhost(ac.getCar(0), dt)
  replay.update(dt)
  session.update()
  drill.update()
  watchKerbs()
  watchStart()
  watchPenalty()
  if enterUntil > 0 then
    if os.clock() > enterUntil or not ac.getSim().isInMainMenu then enterUntil = 0 else ac.tryToStart() end
  end
  reloadTimer = reloadTimer - dt
  if reloadTimer <= 0 then
    reloadTimer = 1
    reload()
  end
  compoundsTimer = compoundsTimer - dt
  if compoundsTimer <= 0 then
    compoundsTimer = 5
    pcall(exportCompounds)
    local ok, err = pcall(exportSetup)
    if not ok then ac.log('RaceCoach: brak listy ustawień auta: ' .. tostring(err)) end
  end
end

function script.windowMain(dt)
  ui.text(session.status())
  ui.text(drill.status())
  ui.text(ref and enabled and ('Duch: ' .. (ghost and (ghost.failed or 'aktywny') or 'czeka na okrążenie')) or 'Duch: brak wzorca albo wyłączony')
  ui.text(events and 'Zapis kontaktów: aktywny' or 'Zapis kontaktów: niedostępny')
  ui.text(carInfo and carInfo.count > 0 and ('Mieszanki opon: ' .. carInfo.count) or 'Mieszanki opon: brak odczytu')
  ui.text(pit and ('Aleja serwisowa: ' .. #pit.x .. ' punktów' .. (pitStatus and ' · wezwanie aktywne' or '')) or 'Aleja serwisowa: brak (tor bez pit_lane.ai)')
end
