'use client';

import { useState } from 'react';

export default function AddSourceForm({ onAdded }: { onAdded: () => void }) {
  const [name, setName] = useState('');
  const [url, setUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const res = await fetch('/api/sources', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, url }),
    });
    setBusy(false);
    if (!res.ok) {
      setError(
        res.status === 409
          ? 'No se pudo agregar. Puede que esa URL ya esté monitoreada.'
          : 'No se pudo agregar. Revisá que la URL empiece con http:// o https://.',
      );
      return;
    }
    setName('');
    setUrl('');
    onAdded();
  }

  return (
    <form className="add" onSubmit={submit}>
      <input aria-label="Nombre" placeholder="Nombre" value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} />
      <input aria-label="URL" placeholder="https://mi-servicio.com/health" value={url} onChange={(e) => setUrl(e.target.value)} required type="url" />
      <button className="btn primary" type="submit" disabled={busy}>
        Agregar servicio
      </button>
      {error && <p className="form-error" role="alert">{error}</p>}
    </form>
  );
}
