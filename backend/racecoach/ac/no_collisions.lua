-- RaceCoach: sesja grupowa bez kolizji między autami (tryb ducha).
-- Skrypt online CSP, który AssettoServer przekazuje stanowiskom przez cfg/csp_extra_options.ini.
--
-- physics.disableCarCollisions unieważnia w AC okrążenie auta, którego dotyczy, dlatego skrypt
-- wyłącza kolizje tylko dla aut pozostałych kierowców (indeks 0 = własne auto zostaje nietknięte).
-- Trzeci argument (CSP 0.2.8+) obejmuje także auta zdalne. Kolizje z torem i barierami zostają.
-- Każde auto jest obsługiwane raz; co sekundę sprawdzamy, czy ktoś nie dołączył.

local done = {}

local function apply()
  local sim = ac.getSim()
  for i = 1, sim.carsCount - 1 do
    local car = ac.getCar(i)
    if car and car.isConnected and not done[i] then
      physics.disableCarCollisions(i, true, true)
      done[i] = true
    elseif car and not car.isConnected then
      done[i] = nil
    end
  end
end

local timer = 0
apply()

function script.update(dt)
  timer = timer + dt
  if timer >= 1 then
    timer = 0
    apply()
  end
end
