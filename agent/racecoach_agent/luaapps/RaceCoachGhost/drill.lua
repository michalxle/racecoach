-- Ćwiczenie jednego zakrętu: pierwszy najazd zapisuje auto w ruchu, a po każdej próbie auto wraca w to samo miejsce z tą samą
-- prędkością. CSP pozwala na to tylko w jeździe solo; gdy odmówi, kursant jedzie całe okrążenia, a agent i tak ocenia odcinek.
local M = {}

local AFTER = 1.0          -- s: chwila na wyjeździe, zanim auto wróci
local STUCK = 2.5          -- s postoju (obrót, żwir), po których próba zaczyna się od nowa
local MIN_SPEED = 40       -- km/h: wolniejszy najazd nie nadaje się do powtarzania

local drill, saved, saving, refused
local prev, leftAt, stoppedAt

local function reset()
  saved, saving, prev, leftAt, stoppedAt = nil, false, nil, nil, nil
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

local function back()
  leftAt, stoppedAt, prev = nil, nil, nil
  if ac.loadCarState(saved) == false then
    refused = true
    ac.setMessage('Ćwiczenie: ' .. drill.name, 'Gra nie pozwala cofnąć auta. Jedź całe okrążenia, ocenimy ten odcinek', nil, 6)
  end
end

function M.update()
  if not drill or refused then return end
  local car, sim = ac.getCar(0), ac.getSim()
  if not car or sim.isInMainMenu or sim.isPaused or sim.isReplayActive then
    prev, stoppedAt = nil, nil
    return
  end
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
  if leftAt and now - leftAt > AFTER or stoppedAt and now - stoppedAt > STUCK then back() end
end

function M.status()
  if not drill then return 'Ćwiczenie zakrętu: wyłączone' end
  return 'Ćwiczenie: ' .. drill.name .. (refused and ' (bez cofania auta)' or saved and ' (auto wraca przed zakręt)' or ' (czeka na pierwszy najazd)')
end

return M
