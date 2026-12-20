-- RaceCoach: zdejmowanie kary nałożonej przez grę w wyścigu na wspólnym serwerze (AssettoServer + CSP).
-- Skrypt online, który AssettoServer przekazuje stanowiskom przez cfg/csp_extra_options.ini. Na serwerze gra nie pozwala
-- zwykłym aplikacjom zmieniać kar, a skryptom serwera tak. Polecenie instruktora przychodzi z agenta przez aplikację
-- RaceCoach na stanowisku (RaceCoachGhost.lua) i działa tylko na własne auto tego stanowiska.

local ok, control = pcall(ac.writeMemoryMappedFile, 'AcTools.CSP.Limited.RaceCoachControl', [[
  int heartbeat; int request; int done;
]])
if not ok then
  ac.log('RaceCoach: brak kanału sterowania wyścigiem: ' .. tostring(control))
  control = nil
end

local last = control and control.request or 0

function script.update(dt)
  if not control then return end
  if physics.allowed() then control.heartbeat = (control.heartbeat + 1) % 2000000000 end
  if control.request == last then return end
  last = control.request
  -- „Brak kary” niczego w grze nie zmienia; działa dopiero kara z zerem okrążeń do odbycia (sprawdzone na dwóch okrążeniach).
  local lifted, err = pcall(physics.setCarPenalty, ac.PenaltyType.MandatoryPits, 0)
  if not lifted then ac.log('RaceCoach: gra nie zdjęła kary: ' .. tostring(err)) end
  control.done = last
end
