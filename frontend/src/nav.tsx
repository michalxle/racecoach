/** Pasek nawigacji panelu instruktora i kursanta; na telefonie także dolne menu. */
import { useRef, useState } from "react";
import type { ReactNode } from "react";
import { ChevronDown, LogOut, Menu, UserCog } from "lucide-react";
import type { User } from "./types";
import { Initials, navigation } from "./ui";
import type { Page } from "./ui";

const shortNames: Partial<Record<Page, string>> = {
  overview: "Pulpit",
  plans: "Plany",
  analysis: "Analiza",
  controls: "Sterowanie",
  settings: "Integracje",
};
/** Co widać na pasku: zawsze, tylko na szerokim ekranie i na dole telefonu; reszta jest w „Więcej”. */
const layouts: Record<
  "instructor" | "trainee",
  Record<"main" | "wide" | "phone", Page[]>
> = {
  instructor: {
    main: ["overview", "stations", "trainees", "plans"],
    wide: ["exercises", "attempts", "analysis"],
    phone: ["overview", "stations", "trainees", "attempts"],
  },
  trainee: {
    main: ["overview", "plans", "attempts", "analysis"],
    wide: ["rankings", "controls"],
    phone: ["overview", "plans", "attempts", "controls"],
  },
};

/** Znak i nazwa – także na logowaniu i ekranie stanowiska. */
export function Logo() {
  return (
    <span className="nl-logo">
      <svg viewBox="0 0 52 44" width="40" height="34" aria-hidden="true">
        <path
          fill="#ff2d43"
          d="M24 0c14 0 24 9 27 21l1 6H31c-4 0-6-2-6-5s2-5 6-5h13C40 9 33 5 24 5 11 5 4 13 4 24c0 5 1 9 3 12l14 8 22-4 6-9H30c-8 0-13-4-13-9s5-9 13-9h18C44 4 35 0 24 0Z"
        />
        <path
          fill="#ff2d43"
          d="M24 2C10 2 1 11 1 24c0 5 1 10 4 13l16 6 22-5 5-8H30c-7 0-11-3-11-8s4-8 11-8h17C42 6 34 2 24 2Z"
        />
      </svg>
      <b>RACECOACH</b>
    </span>
  );
}

export function TopNav({
  page,
  onPage,
  user,
  connected,
  onAccount,
  onLogout,
  allowed,
}: {
  page: Page;
  onPage: (p: Page) => void;
  user: User;
  connected: boolean;
  onAccount: () => void;
  onLogout: () => void;
  allowed: Page[];
}) {
  const privileged = user.role !== "trainee";
  const { main, wide, phone } = layouts[privileged ? "instructor" : "trainee"];
  const items = navigation
    .filter((n) => allowed.includes(n.id))
    .map((n) => ({
      ...n,
      short: shortNames[n.id] ?? n.name,
    }));
  const link = (id: Page, extra = "") => {
    const n = items.find((x) => x.id === id)!;
    return (
      <button
        key={id}
        className={`nl-link ${extra} ${page === id ? "active" : ""}`}
        aria-current={page === id ? "page" : undefined}
        onClick={() => onPage(id)}
      >
        <n.icon size={20} />
        {n.short}
      </button>
    );
  };
  const menu = (hidden: Page[]) =>
    items.map((n) => (
      <button
        key={n.id}
        className={hidden.includes(n.id) ? "nl-dup" : ""}
        onClick={() => onPage(n.id)}
      >
        <n.icon size={16} />
        {n.name}
      </button>
    ));
  return (
    <>
      <header className="nl-top">
        <div className="nl-bar">
          <button
            className="nl-home"
            aria-label="RaceCoach – pulpit"
            onClick={() => onPage("overview")}
          >
            <Logo />
          </button>
          <nav className="nl-nav" aria-label="Nawigacja główna">
            {main.map((id) => link(id))}
            {wide.map((id) => link(id, "nl-wide"))}
            <Dropdown
              className={
                items.length > main.length + wide.length ? "" : "nl-narrow"
              }
              label={
                <>
                  Więcej <ChevronDown size={14} />
                </>
              }
              active={![...main, ...wide].includes(page)}
            >
              {items
                .filter((n) => !main.includes(n.id))
                .map((n) => (
                  <button
                    key={n.id}
                    className={wide.includes(n.id) ? "nl-narrow" : ""}
                    onClick={() => onPage(n.id)}
                  >
                    <n.icon size={16} />
                    {n.name}
                  </button>
                ))}
            </Dropdown>
          </nav>
          <Dropdown
            right
            label={
              <>
                <Initials name={user.name} />
                <span className="nl-user">
                  {user.nickname || user.name}
                  <small>
                    <i className={connected ? "" : "off"} />
                    {!connected
                      ? "Brak połączenia"
                      : privileged
                        ? "Instruktor"
                        : "Kursant"}
                  </small>
                </span>
                <ChevronDown size={14} />
              </>
            }
          >
            <button onClick={onAccount}>
              <UserCog size={16} />
              Moje konto
            </button>
            <button onClick={onLogout}>
              <LogOut size={16} />
              Wyloguj
            </button>
          </Dropdown>
        </div>
      </header>
      <nav className="nl-phone" aria-label="Nawigacja na telefonie">
        {phone.map((id) => link(id))}
        <Dropdown
          up
          right
          active={!phone.includes(page)}
          label={
            <>
              <Menu size={20} />
              Więcej
            </>
          }
        >
          {menu(phone)}
        </Dropdown>
      </nav>
    </>
  );
}

/** Menu zamykane wyborem, kliknięciem obok i klawiszem Esc. */
function Dropdown({
  label,
  children,
  active = false,
  right = false,
  up = false,
  className = "",
}: {
  label: ReactNode;
  children: ReactNode;
  active?: boolean;
  right?: boolean;
  up?: boolean;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  return (
    <div
      ref={box}
      className={`nl-drop ${right ? "right" : ""} ${up ? "up" : ""} ${className}`}
      onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
      onBlur={(e) => {
        if (!box.current?.contains(e.relatedTarget)) setOpen(false);
      }}
    >
      <button
        className={`nl-link ${active ? "active" : ""}`}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {label}
      </button>
      {open && (
        <div
          className="nl-menu"
          // Safari nie daje fokusu klikniętym przyciskom; bez tego onBlur zamknąłby menu przed kliknięciem.
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => setOpen(false)}
        >
          {children}
        </div>
      )}
    </div>
  );
}
