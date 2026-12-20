/** Link do widoku sali na telewizor: włączenie, nowy kod i wyłączenie. */
import { useEffect, useState } from "react";
import { Copy, ExternalLink, Power, RefreshCw } from "lucide-react";
import { api, post } from "./api";
import { Dialog } from "./ui";

type Link = { code: string | null; path: string | null; host: string };

export function HallLinkDialog({
  onClose,
  notify,
}: {
  onClose: () => void;
  notify: (text: string, error?: boolean) => void;
}) {
  const [link, setLink] = useState<Link | null>(null);
  const run = (action: Promise<Link>) =>
    action.then(setLink).catch((e: Error) => notify(e.message, true));
  useEffect(() => {
    void run(api<Link>("/hall/link"));
  }, []);
  // Telewizor nie zna adresu localhost, więc podajemy adres tego komputera w sieci.
  const port = location.port ? `:${location.port}` : "";
  const host = ["localhost", "127.0.0.1"].includes(location.hostname)
    ? link?.host
    : location.hostname;
  const address = link?.path
    ? `${location.protocol}//${host}${port}${link.path}`
    : "";
  return (
    <Dialog
      title="Widok sali"
      subtitle="Ekran na telewizor: kto jedzie, klasyfikacja i kolejka"
      onClose={onClose}
    >
      {link && !link.code && (
        <>
          <p>
            Link działa bez logowania i pokazuje tylko nicki oraz czasy. Niczego
            nie da się z niego zmienić.
          </p>
          <button
            className="button"
            onClick={() => void run(post<Link>("/hall/link"))}
          >
            <Power size={15} />
            Włącz widok sali
          </button>
        </>
      )}
      {address && (
        <>
          <label>
            Adres do otwarcia na telewizorze
            <input
              readOnly
              value={address}
              onFocus={(e) => e.target.select()}
            />
          </label>
          <div className="hall-actions">
            <button
              className="button"
              onClick={() => window.open(link!.path!, "_blank", "noopener")}
            >
              <ExternalLink size={15} />
              Otwórz
            </button>
            <button
              className="button secondary"
              onClick={() =>
                (navigator.clipboard?.writeText(address) ?? Promise.reject())
                  .then(() => notify("Adres skopiowany."))
                  .catch(() =>
                    notify("Zaznacz adres i skopiuj go ręcznie.", true),
                  )
              }
            >
              <Copy size={15} />
              Kopiuj adres
            </button>
            <button
              className="button secondary"
              title="Dotychczasowy adres przestanie działać"
              onClick={() => void run(post<Link>("/hall/link"))}
            >
              <RefreshCw size={15} />
              Nowy kod
            </button>
            <button
              className="button secondary"
              onClick={() =>
                void run(api<Link>("/hall/link", { method: "DELETE" }))
              }
            >
              <Power size={15} />
              Wyłącz
            </button>
          </div>
        </>
      )}
    </Dialog>
  );
}
