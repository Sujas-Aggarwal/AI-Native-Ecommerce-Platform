import React, { useState } from 'react';
import { Camera, Trash2 } from 'lucide-react';
import { Link, useOutletContext } from 'react-router-dom';
import { request, uploadFile } from './api';

export function ShopProfile({ savedPhoto, savedPortrait, savedPortraitAiReady }) {
  const { notify } = useOutletContext();
  const [photo, setPhoto] = useState({ photo_url: savedPhoto, portrait_url: savedPortrait, portrait_ai_ready: savedPortraitAiReady });
  const photoUrl = photo.photo_url;
  const portraitUrl = photo.portrait_url;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function changePhoto(file) {
    setError('');
    setBusy(true);
    try {
      const result = file
        ? await uploadFile('/api/profile/photo', file, { method: 'PUT' })
        : await request('/api/profile/photo', { method: 'DELETE' });
      setPhoto(result);
      notify(file ? 'AI portrait ready' : 'Try-on photo removed', { informational: !file });
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  async function prepareSaved() {
    setError('');
    setBusy(true);
    try {
      setPhoto(await request('/api/profile/photo/prepare', { method: 'POST' }));
      notify('AI portrait ready');
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="shop-profile" aria-labelledby="try-on-photo-title">
    <div className="profile-photo-row">
      <div className="profile-photo">
        {photoUrl ? <img src={portraitUrl || photoUrl} alt={portraitUrl ? 'Your prepared try-on portrait' : 'Your saved photo'} /> : <Camera size={24} aria-hidden="true" />}
      </div>
      <div>
        <h3 id="try-on-photo-title">Try-on photo</h3>
        <p>{photo.portrait_ai_ready
          ? 'Your AI portrait is ready to reuse across frame previews.'
          : portraitUrl ? 'Your saved portrait is available. Updating it creates a new AI studio edit.'
            : 'Use a clear JPEG, PNG, or WebP of one person, up to 5 MB. OpenAI edits it once into a front-facing studio portrait.'}</p>
      </div>
    </div>
    {photo.portrait_ai_ready && <p className="match-note">Replacing the photo sends the new image to OpenAI for a fresh edit.</p>}
    {error && <p className="status error" role="alert">{error}</p>}
    <div className="inline-actions">
      <label className="secondary photo-upload">
        <Camera size={16} aria-hidden="true" /> {photoUrl ? 'Replace and edit with AI' : 'Upload and edit with AI'}
        <input type="file" aria-label={photoUrl ? 'Replace and edit with AI' : 'Upload and edit with AI'}
          accept="image/jpeg,image/png,image/webp" disabled={busy} onChange={(event) => {
            const file = event.target.files[0];
            event.target.value = '';
            if (file) changePhoto(file);
          }} />
      </label>
      {portraitUrl && <Link className="secondary" to="/try-on">Try on frames</Link>}
      {portraitUrl && <a className="text-button" href={portraitUrl} target="_blank" rel="noreferrer">View portrait</a>}
      {photoUrl && !photo.portrait_ai_ready && <button className="secondary" disabled={busy} onClick={prepareSaved}>{portraitUrl ? 'Update studio portrait' : 'Prepare saved photo with AI'}</button>}
      {photoUrl && <button className="text-button" disabled={busy} onClick={() => changePhoto()}>
        <Trash2 size={15} /> Remove photo
      </button>}
      {busy && <span role="status">Creating your AI portrait…</span>}
    </div>
  </section>;
}
