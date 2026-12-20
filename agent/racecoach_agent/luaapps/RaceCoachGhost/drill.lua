-- Ćwiczenie jednego zakrętu: pierwszy najazd zapisuje auto w ruchu, a po każdej próbie auto wraca w to samo miejsce z tą samą
-- prędkością. Powrót zasłania krótkie zaciemnienie, a odliczanie daje czas na złapanie kierownicy i gazu.
-- CSP pozwala na to tylko w jeździe solo; gdy odmówi, kursant jedzie całe okrążenia, a agent i tak ocenia odcinek.
local M = {}

local AFTER = 1.0          -- s: chwila na wyjeździe, zanim auto wróci
local STUCK = 2.5          -- s postoju (obrót, żwir), po których próba zaczyna się od nowa
local MIN_SPEED = 40       -- km/h: wolniejszy najazd nie nadaje się do powtarzania
local FADE = 0.35          -- s: zaciemnienie przed powrotem
local HOLD = 3.0           -- s: odliczanie, auto czeka przed zakrętem
-- Kroki ustalania zawieszenia po wczytaniu. Przy domyślnych 5 koła nie trafiały na swoje miejsce i zawieszenie wyrzucało
-- auto w powietrze (zmierzone w grze); przy 30 auto rusza gładko z zapisaną prędkością.
local SETTLE = 30

local drill, saved, saving, refused
local prev, leftAt, stoppedAt
local phase, phaseAt       -- powrót: 'fade' (zaciemnienie), potem 'hold' (odliczanie)

local function reset()
  saved, saving, prev, leftAt, stoppedAt, phase = nil, false, nil, nil, nil, nil
end

-- Droga po torze od a do b jako część okrążenia (także przez linię mety).
local function ahead(a, b) return (b - a) % 1 end

-- Dane z overlay.json: {id, name, from, start, to}; from = miejsce, w które auto wraca.
function M.set(data)
  if (data and data.id) == (drill and drill.id) then return end
  drill, refused = data, false
  reset()
end

local function save()
  saving = true
  local wanted = drill.id
  ac.saveCarStateAsync(function (err, data)
    saving = false
    if not drill or drill.id ~= wanted then return end
    if err and err ~= '' or not data then
      refused = true
      ac.log('RaceCoach: nie udało się zapisać auta przed zakrętem: ' .. tostring(err))
      return
    end
    saved = data
    ac.setMessage('Ćwiczenie: ' .. drill.name, 'Po każdej próbie auto wróci przed zakręt. Nowy najazd: zjedź do boksu', nil, 5)
  end)
end

local function put()
  if ac.loadCarState(saved, SETTLE) ~= false then return true end
  refused, phase = true, nil
  ac.setMessage('Ćwiczenie: ' .. drill.name, 'Gra nie pozwala cofnąć auta. Jedź całe okrążenia, ocenimy ten odcinek', nil, 6)
  return false
end

-- Auto stoi przed zakrętem, bo do końca odliczania w każdej klatce wraca do zapisanego stanu; ostatnie wczytanie je puszcza.
local function returning(now)
  if phase == 'fade' then
    if now - phaseAt < FADE then return end
    if put() then phase, phaseAt = 'hold', now end
  elseif put() and now - phaseAt >= HOLD then
    phase, prev, leftAt, stoppedAt = nil, nil, nil, nil
  end
end

function M.update()
  if not drill or refused then return end
  local car, sim = ac.getCar(0), ac.getSim()
  if not car or sim.isInMainMenu or sim.isPaused or sim.isReplayActive then
    prev, stoppedAt = nil, nil
    if sim.isInMainMenu then phase = nil end
    return
  end
  if phase then returning(os.clock()) return end
  if car.isInPitlane or car.isInPit then
    reset()                 -- wyjazd z boksu: nowy najazd
    return
  end
  local s, now = car.splinePosition, os.clock()
  local before = prev
  prev = s
  if not saved then
    if not saving and before and car.speedKmh > MIN_SPEED and ahead(before, drill.from) < 0.01 and ahead(drill.from, s) < 0.01 then save() end
    return
  end
  if ahead(drill.from, s) <= ahead(drill.from, drill.to) then leftAt = nil else leftAt = leftAt or now end
  if car.speedKmh < 5 then stoppedAt = stoppedAt or now else stoppedAt = nil end
  if leftAt and now - leftAt > AFTER or stoppedAt and now - stoppedAt > STUCK then phase, phaseAt = 'fade', now end
end

-- Zaciemnienie i odliczanie; true = na ekranie jest tylko to.
function M.hud()
  if not phase then return false end
  local size, passed = ui.windowSize(), os.clock() - phaseAt
  local dark = phase == 'fade' and passed / FADE or 1 - 0.75 * math.saturate((passed - 0.2) / 0.5)
  ui.drawRectFilled(vec2(), size, rgbm(0.02, 0.03, 0.05, math.saturate(dark)))
  if phase == 'hold' then
    local left = tostring(math.max(1, math.ceil(HOLD - passed)))
    local big = ui.measureDWriteText(left, 120)
    ui.dwriteDrawText(left, 120, vec2((size.x - big.x) / 2, size.y * 0.3), rgbm.colors.white)
    local text = drill.name .. ': złap kierownicę i dodaj gazu'
    local small = ui.measureDWriteText(text, 24)
    ui.dwriteDrawText(text, 24, vec2((size.x - small.x) / 2, size.y * 0.3 + 150), rgbm.colors.white)
  end
  return true
end

function M.status()
  if not drill then return 'Ćwiczenie zakrętu: wyłączone' end
  return 'Ćwiczenie: ' .. drill.name .. (refused and ' (bez cofania auta)' or saved and ' (auto wraca przed zakręt)' or ' (czeka na pierwszy najazd)')
end

return M
