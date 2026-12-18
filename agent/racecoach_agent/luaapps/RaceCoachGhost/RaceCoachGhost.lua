-- RaceCoach Ghost: znacznik okrążenia wzorcowego na torze i zapis kontaktów (aplikacja Lua CSP).
--
-- Agent RaceCoach zapisuje w apps/python/RaceCoach plik reference.json (przebieg wzorca: czas, x, z
-- w 500 punktach toru) i overlay.json (m.in. "ghost": włączony/wyłączony w sesji). Skrypt rysuje
-- półprzezroczysty pierścień ze strzałką kierunku tam, gdzie wzorzec był w tej samej chwili okrążenia.
-- Kontakty z innym autem albo z barierą trafiają przez pamięć współdzieloną do agenta (incydenty).

local base = ac.getFolder(ac.FolderID.ACAppsPython) .. '/RaceCoach/'
local ref, refId, enabled = nil, nil, true
local reloadTimer = 0

local function readJson(name)
  local raw = io.load(base .. name, nil)
  if not raw then return nil end
  local ok, data = pcall(JSON.parse, raw)
  return ok and data or nil
end

local function reload()
  local overlay = readJson('overlay.json') or {}
  enabled = overlay.ghost ~= false
  local data = readJson('reference.json')
  if not data or data.none or not data.t or not data.x then
    ref, refId = nil, nil
  elseif data.id ~= refId then
    ref, refId = data, data.id
  end
end

-- Pozycja wzorca po czasie okrążenia (ms): x, z, kierunek, pozycja na torze 0..1.
local function refPoint(ms)
  local t, n = ref.t, #ref.t
  if n < 3 or ms <= 0 or ms > (ref.time_ms or t[n]) then return nil end
  local lo, hi = 1, n
  while lo < hi do
    local mid = math.floor((lo + hi + 1) / 2)
    if t[mid] <= ms then lo = mid else hi = mid - 1 end
  end
  local j = math.min(n, lo + 1)
  local span = t[j] - t[lo]
  local f = span > 0 and math.min(1, math.max(0, (ms - t[lo]) / span)) or 0
  local x = ref.x[lo] + (ref.x[j] - ref.x[lo]) * f
  local z = ref.z[lo] + (ref.z[j] - ref.z[lo]) * f
  local k = math.min(n, lo + 3)
  return x, z, ref.x[k] - ref.x[lo], ref.z[k] - ref.z[lo], (lo - 1 + f) / n
end

local up = vec3(0, 1, 0)
local fill, edge = rgbm(0.35, 0.8, 1, 0.3), rgbm(0.35, 0.8, 1, 0.9)

render.on('main.root.transparent', function ()
  if not enabled or not ref then return end
  local car = ac.getCar(0)
  if not car or car.isInPitlane then return end
  local x, z, dx, dz, progress = refPoint(car.lapTimeMs)
  if not x then return end
  local y = car.position.y
  if ac.hasTrackSpline() then y = ac.trackProgressToWorldCoordinate(progress).y end
  local dir = vec3(dx, 0, dz)
  if dir:length() < 0.01 then return end
  dir:normalize()
  local pos = vec3(x, y + 0.05, z)
  render.circle(pos, up, 1.7, fill, edge)
  local lift = vec3(0, 0.7, 0)
  render.debugArrow(pos + lift - dir * 2, pos + lift + dir * 2, 0.6, edge)
end)

-- Kontakty: pierścień 8 ostatnich zdarzeń; agent odczytuje nowe po liczniku.
-- CSP zgłasza kolizję także na tarkach, trawie i żwirze – kind 2 to tylko kandydat na kontakt z barierą.
-- Agent (contacts.py) uznaje go dopiero przy wyraźnym uderzeniu (uszkodzenia, przeciążenie, nagły spadek
-- prędkości bez hamowania) i łączy powtórzenia z jednego uderzenia.
local okEvents, events = pcall(ac.writeMemoryMappedFile, 'AcTools.CSP.Limited.RaceCoachEvents', [[
  int version; int counter; int kind[8]; float x[8]; float z[8]; float speed[8]; float progress[8]; int lap[8]; int other[8];
]])
if not okEvents then
  ac.log('RaceCoach: brak kanału zdarzeń: ' .. tostring(events))
  events = nil
end

if events then
  events.version = 1
  ac.onCarCollision(0, function ()
    local car = ac.getCar(0)
    if not car then return end
    local slot = events.counter % 8
    events.kind[slot] = car.collidedWith ~= 0 and 1 or 2  -- 1 = inne auto, 2 = tor/bariera
    events.x[slot] = car.position.x
    events.z[slot] = car.position.z
    events.speed[slot] = car.speedKmh
    events.progress[slot] = car.splinePosition
    events.lap[slot] = car.lapCount
    events.other[slot] = car.collidedWith
    events.counter = events.counter + 1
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

local function putString(target, size, text)
  text = tostring(text or '')
  local n = math.min(#text, size - 1)
  for j = 1, n do target[j - 1] = text:byte(j) end
  target[n] = 0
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

local compoundsTimer = 0

function script.update(dt)
  reloadTimer = reloadTimer - dt
  if reloadTimer <= 0 then
    reloadTimer = 2
    reload()
  end
  compoundsTimer = compoundsTimer - dt
  if compoundsTimer <= 0 then
    compoundsTimer = 5
    pcall(exportCompounds)
  end
end

function script.windowMain(dt)
  ui.text(ref and enabled and 'Wzorzec na torze: aktywny' or 'Wzorzec na torze: brak/wyłączony')
  ui.text(events and 'Zapis kontaktów: aktywny' or 'Zapis kontaktów: niedostępny')
  ui.text(carInfo and carInfo.count > 0 and ('Mieszanki opon: ' .. carInfo.count) or 'Mieszanki opon: brak odczytu')
end
