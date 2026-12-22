'use client';

import { useState } from 'react';

function messageForStatus(status: number): string {
  if (status === 409) return 'Esa URL ya está monitoreada.';
  if (status === 422) return 'Revisá el nombre y que la URL sea válida (http:// o https://).';
  if (status === 400) return 'Esa URL no está permitida o no se pudo resolver el host.';
  if (status === 401) return 'No autorizado. Falta la clave de API.';
  return 'No se pudo agregar el servicio.';
}

export default function AddSourceForm({ onAdded }: { onAdded: () => void }) {
  const [name, setName] = useState('');
  const [url, setUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await fetch('/api/sources', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim(), url: url.trim() }),
      });
      if (!res.ok) {
        setError(messageForStatus(res.status));
        return;
      }
      setName('');
      setUrl('');
      onAdded();
    } catch {
      setError('No se pudo conectar con la API. Verificá que esté corriendo.');
    } finally {
      setBusy(false);
    }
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
