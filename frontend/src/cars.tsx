/** Zdjęcia aut z gry zainstalowanej na komputerze centrali: miniatura i powiększenie. */
import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { ReactNode } from "react";
import { CarFront } from "lucide-react";
import { Dialog } from "./ui";
import type { CarPreviews } from "./types";

/** Nazwy aut: z gry na centrali, a pierwszeństwo mają te zgłoszone przez stanowiska. */
export const carNamesWith = (
  names: Record<string, string>,
  previews: CarPreviews,
) => ({
  ...Object.fromEntries(
    Object.entries(previews).map(([id, c]) => [id, c.name]),
  ),
  ...names,
});

const photo = (car: string) => `/api/cars/${encodeURIComponent(car)}/preview`;

const Photos = createContext<{
  names: Record<string, string>;
  previews: CarPreviews;
  open: (car: string) => void;
}>({ names: {}, previews: {}, open: () => {} });

/** Spis zdjęć dla całej strony i jedno okno powiększenia, wspólne dla wszystkich miniatur. */
export function CarPhotos({
  names,
  previews,
  children,
}: {
  names: Record<string, string>;
  previews: CarPreviews;
  children: ReactNode;
}) {
  const [car, setCar] = useState("");
  const before = useRef<Element | null>(null);
  const value = useMemo(
    () => ({
      names,
      previews,
      open: (id: string) => {
        before.current = document.activeElement;
        setCar(id);
      },
    }),
    [names, previews],
  );
  // Po zamknięciu klawiatura wraca tam, gdzie była (np. do wyszukiwarki otwartej listy).
  useEffect(() => {
    if (!car && before.current instanceof HTMLElement)
      before.current.focus({ preventScroll: true });
  }, [car]);
  const info = previews[car];
  return (
    <Photos.Provider value={value}>
      {children}
      {car && (
        <div className="car-photo">
          <Dialog
            title={names[car] ?? info?.name ?? car}
            subtitle={[info?.brand, info?.class, car]
              .filter(Boolean)
              .join(" · ")}
            onClose={() => setCar("")}
          >
            <img src={photo(car)} alt={names[car] ?? info?.name ?? car} />
          </Dialog>
        </div>
      )}
    </Photos.Provider>
  );
}

/** Miniatura auta. Kliknięcie powiększa zdjęcie i nie wybiera pozycji, przy której stoi. */
export function CarThumb({
  car,
  large,
  still,
}: {
  car: string;
  large?: boolean;
  /** Sam obrazek, bez powiększania (wewnątrz innego przycisku). */
  still?: boolean;
}) {
  const { names, previews, open } = useContext(Photos);
  const [broken, setBroken] = useState("");
  const name = names[car] ?? previews[car]?.name ?? car;
  const className = `car-thumb${large ? " large" : ""}`;
  if (!previews[car] || broken === car)
    return (
      <span
        className={`${className} none`}
        title={`${name}: brak zdjęcia na serwerze`}
      >
        <CarFront size={large ? 24 : 16} aria-hidden />
      </span>
    );
  const image = (
    <img
      src={photo(car)}
      alt=""
      loading="lazy"
      onError={() => setBroken(car)}
    />
  );
  if (still) return <span className={className}>{image}</span>;
  return (
    <button
      type="button"
      className={className}
      aria-label={`Powiększ zdjęcie: ${name}`}
      title="Powiększ zdjęcie"
      onMouseDown={(e) => {
        e.preventDefault();
        e.stopPropagation();
      }}
      onClick={(e) => {
        e.stopPropagation();
        open(car);
      }}
    >
      {image}
    </button>
  );
}
