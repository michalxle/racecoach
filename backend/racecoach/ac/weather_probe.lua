-- RaceCoach: odczyt pogody na stanowisku w sesji grupowej (AssettoServer + CSP).
-- Skrypt online, który AssettoServer przekazuje stanowiskom przez cfg/csp_extra_options.ini.
-- Niczego nie zmienia w grze: tylko co klatkę zapisuje do pamięci współdzielonej deszcz, mokrość
-- i wodę, których gra faktycznie używa (ac.getSim), oraz to, czy działa RainFX (fizyka deszczu).
-- Agent RaceCoach przekazuje te wartości centrali, która porównuje je z celem z serwera (audyt A03).
-- Układ musi odpowiadać PROBE_FORMAT w agent/racecoach_agent/csp_weather.py.

local ok, probe = pcall(ac.writeMemoryMappedFile, 'AcTools.CSP.Limited.RaceCoachProbe', [[
  int version; int heartbeat; float simRain; float simWetness; float simWater; int rainFx;
]])
if not ok then
  ac.log('RaceCoach: brak kanału odczytu pogody: ' .. tostring(probe))
  probe = nil
end

local function rainFxActive()
  local okModule, active = pcall(function () return ac.isModuleActive(ac.CSPModuleID.RainFX) end)
  if not okModule then return -1 end
  return active and 1 or 0
end

function script.update(dt)
  if not probe then return end
  local sim = ac.getSim()
  probe.version = 1
  probe.heartbeat = (probe.heartbeat + 1) % 2000000000
  probe.simRain = tonumber(sim.rainIntensity) or -1
  probe.simWetness = tonumber(sim.rainWetness) or -1
  probe.simWater = tonumber(sim.rainWater) or -1
  probe.rainFx = rainFxActive()
end
