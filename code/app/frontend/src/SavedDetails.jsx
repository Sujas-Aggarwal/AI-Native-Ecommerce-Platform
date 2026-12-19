import React, { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react';
import { request } from './api';

const ADDRESS = 'addresses';
const PRESCRIPTION = 'prescriptions';
const addressFields = [
  ['label', 'Address label', { placeholder: 'Home or work' }],
  ['recipient', 'Recipient', { autoComplete: 'shipping name' }],
  ['phone', 'Phone', { type: 'tel', autoComplete: 'shipping tel', maxLength: 19 }],
  ['line1', 'Street address', { autoComplete: 'shipping address-line1', maxLength: 180 }],
  ['line2', 'Apartment or landmark (optional)', { autoComplete: 'shipping address-line2', maxLength: 180 }],
  ['pin_code', 'PIN code', { inputMode: 'numeric', pattern: '[1-9][0-9]{5}', maxLength: 6, autoComplete: 'shipping postal-code' }],
  ['city', 'City', { autoComplete: 'shipping address-level2' }],
  ['state', 'State or union territory', { autoComplete: 'shipping address-level1' }],
];

const eyeFields = [
  ['sphere', 'Sphere (SPH)', { required: true }],
  ['cylinder', 'Cylinder (CYL)', {}],
  ['axis', 'Axis', { type: 'number', min: 0, max: 180, step: 1 }],
  ['add', 'Addition (ADD)', {}],
];

export function useSavedDetails() {
  const [records, setRecords] = useState(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([ADDRESS, PRESCRIPTION].map((type) => request(`/api/profile/${type}`, { signal: controller.signal })))
      .then(([addresses, prescriptions]) => setRecords({ addresses, prescriptions }))
      .catch((failure) => { if (failure.name !== 'AbortError') setError(failure.message); });
    return () => controller.abort();
  }, [attempt]);

  function save(type, value) {
    setRecords((current) => {
      const entries = current[type];
      return {
        ...current,
        [type]: entries.some((entry) => entry.id === value.id)
          ? entries.map((entry) => entry.id === value.id ? value : entry) : [...entries, value],
      };
    });
  }

  function remove(type, id) {
    setRecords((current) => ({ ...current, [type]: current[type].filter((entry) => entry.id !== id) }));
  }

  function retry() {
    setError('');
    setAttempt((current) => current + 1);
  }

  return { records, error, save, remove, retry };
}

export function SavedDetailsStatus({ error, retry }) {
  return error ? <div><p className="status error" role="alert">{error}</p><button className="secondary" onClick={retry}>Try again</button></div>
    : <p role="status">Loading your saved details…</p>;
}

function addressPayload(form) {
  return Object.fromEntries(addressFields.map(([name]) => [name, form.get(name).trim()]));
}

function prescriptionPayload(form, pdMode) {
  function readEye(side) {
    return Object.fromEntries(eyeFields.map(([field]) => [field, form.get(`${side}_${field}`) || null]));
  }
  return {
    name: form.get('name').trim(),
    right: readEye('right'),
    left: readEye('left'),
    pd: pdMode === 'total' ? form.get('pd') || null : null,
    right_pd: pdMode === 'per_eye' ? form.get('right_pd') || null : null,
    left_pd: pdMode === 'per_eye' ? form.get('left_pd') || null : null,
  };
}

function EyeFields({ side, label, record }) {
  return <fieldset className="prescription-eye">
    <legend>{label}</legend>
    <div className="detail-grid">
      {eyeFields.map(([name, text, properties]) => <label key={name}>{text}
        <input type="text" maxLength={7} name={`${side}_${name}`} defaultValue={record?.[name] ?? ''} {...properties} />
      </label>)}
    </div>
  </fieldset>;
}

export function AddressSummary({ address }) {
  return <span className="detail-address">
    <span>{address.recipient}</span>
    <span>{[address.line1, address.line2].filter(Boolean).join(', ')}</span>
    <span>{address.city}, {address.state} {address.pin_code}</span>
  </span>;
}

export function hasPD(prescription) {
  return prescription.pd != null || (prescription.right_pd != null && prescription.left_pd != null);
}

export function DetailForm({ type, record, draft, correctedFields, onSaved, onCancel, confirmDraft, reviewHandle, forCheckout = false }) {
  const values = record ?? draft;
  const isAddress = type === ADDRESS;
  const [pdMode, setPDMode] = useState((values?.right_pd != null || values?.left_pd != null) ? 'per_eye' : 'total');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const formRef = useRef(null);
  const saving = useRef(false);
  const editedFields = useRef(new Set());
  const previousDraft = useRef(draft);

  useLayoutEffect(() => {
    if (!isAddress || !draft) return;
    for (const [name] of addressFields) {
      if (correctedFields?.includes(name) && previousDraft.current?.[name] !== draft[name]) {
        editedFields.current.delete(name);
      }
      if (!editedFields.current.has(name)) formRef.current.elements.namedItem(name).value = draft[name] ?? '';
    }
    previousDraft.current = draft;
  }, [draft, isAddress, correctedFields]);

  async function save() {
    const form = formRef.current;
    if (saving.current) return { status: 'busy' };
    if (!form?.reportValidity()) {
      return { status: 'invalid', message: 'Fill in the highlighted fields in the review form, then ask me to save again.' };
    }
    const fields = new FormData(form);
    const body = isAddress ? addressPayload(fields) : prescriptionPayload(fields, pdMode);
    saving.current = true;
    setBusy(true);
    setError('');
    try {
      const path = `/api/profile/${type}${record ? `/${record.id}` : ''}`;
      const result = confirmDraft ? await confirmDraft(body) : await request(path, { method: record ? 'PUT' : 'POST', body });
      onSaved(result);
      return { status: 'saved' };
    } catch (failure) {
      setError(failure.message);
      return { status: 'invalid', message: failure.message };
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  useImperativeHandle(reviewHandle, () => ({ kind: isAddress ? 'address' : 'prescription', save }));

  return <form ref={formRef} className="saved-details-form" onSubmit={(event) => {
    event.preventDefault();
    save();
  }}>
    {!confirmDraft && <h3>{record ? 'Edit' : 'Add'} {isAddress ? 'address' : 'prescription'}</h3>}
    {isAddress ? <>
      <p>Delivery is available within India.</p>
      <div className="detail-grid">
        {addressFields.map(([name, label, properties]) => <label key={name}>{label}
          <input name={name} defaultValue={values?.[name] ?? ''} maxLength={100} required={name !== 'line2'} {...properties}
            onChange={draft ? () => editedFields.current.add(name) : undefined} />
        </label>)}
      </div>
    </> : <>
      <p>Copy the values and signs from the wearer’s prescription. Enter 0 if the sphere is listed as plano.</p>
      <label>Wearer’s name<input name="name" placeholder="Name or nickname" defaultValue={values?.name ?? ''} maxLength={100} required /></label>
      <div className="detail-grid">
        <EyeFields side="right" label="Right eye (OD)" record={values?.right} />
        <EyeFields side="left" label="Left eye (OS)" record={values?.left} />
      </div>
      <label>How is pupillary distance (PD) listed?
        <select value={pdMode} onChange={(event) => setPDMode(event.target.value)}>
          <option value="total">One total measurement</option>
          <option value="per_eye">Separate values for each eye</option>
        </select>
      </label>
      {pdMode === 'total' ? <label>Total PD (mm)<input name="pd" type="number" min="0.01" max="100" step="0.01" defaultValue={values?.pd ?? ''} required={forCheckout} /></label>
        : <div className="detail-grid">
          <label>Right PD (mm)<input name="right_pd" type="number" min="0.01" max="100" step="0.01" defaultValue={values?.right_pd ?? ''} required={forCheckout} /></label>
          <label>Left PD (mm)<input name="left_pd" type="number" min="0.01" max="100" step="0.01" defaultValue={values?.left_pd ?? ''} required={forCheckout} /></label>
        </div>}
      {!forCheckout && <p className="match-note">You can save the prescription now and enter PD before checkout.</p>}
    </>}
    {error && <p className="status error" role="alert">{error}</p>}
    <div className="detail-actions">
      <button className="primary" disabled={busy}>{busy ? 'Saving…' : isAddress ? 'Save address' : 'Save prescription'}</button>
      <button className="text-button" type="button" disabled={busy} onClick={onCancel}>Cancel</button>
    </div>
  </form>;
}

function DetailSection({ type, records, onSaved, onRemoved, notify }) {
  const [editor, setEditor] = useState(null);
  const [removing, setRemoving] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const address = type === ADDRESS;

  async function remove(record) {
    setBusy(true);
    setError('');
    try {
      await request(`/api/profile/${type}/${record.id}`, { method: 'DELETE' });
      onRemoved(type, record.id);
      setRemoving(null);
      notify(address ? 'Address removed' : 'Prescription removed');
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="account-section">
    <h2>{address ? 'Saved addresses' : 'Prescription profiles'}</h2>
    {records.length ? <ul className="saved-details-list">
      {records.map((record) => {
        const name = address ? record.label : record.name;
        return <li key={record.id}>
          <div>
            <strong>{name}</strong>
            {address ? <AddressSummary address={record} /> : <div className="match-note">{hasPD(record) ? 'Ready to select at checkout' : 'PD needed at checkout'}</div>}
          </div>
          {removing === record.id ? <div className="detail-actions">
            <button className="secondary" disabled={busy} onClick={() => remove(record)}>Confirm removal</button>
            <button className="text-button" disabled={busy} onClick={() => setRemoving(null)}>Cancel</button>
          </div> : <div className="detail-actions">
            <button className="text-button" aria-label={`Edit ${name}`} disabled={!!editor} onClick={() => { setRemoving(null); setEditor({ record }); }}>Edit</button>
            <button className="text-button" aria-label={`Remove ${name}`} disabled={busy || !!editor} onClick={() => setRemoving(record.id)}>Remove</button>
          </div>}
        </li>;
      })}
    </ul> : <p>{address ? 'Save an address to use at checkout.' : 'Save prescriptions for yourself or anyone you shop for.'}</p>}
    {error && <p className="status error" role="alert">{error}</p>}
    {editor ? <DetailForm key={editor.record?.id || 'new'} type={type} record={editor.record} onCancel={() => setEditor(null)}
      onSaved={(record) => { onSaved(type, record); setEditor(null); notify(address ? 'Address saved' : 'Prescription saved'); }} />
      : <button className="secondary" disabled={busy} onClick={() => { setRemoving(null); setEditor({}); }}>
        {address ? 'Add address' : 'Add a wearer'}
      </button>}
  </section>;
}

export function SavedDetails({ notify }) {
  const { records, error, save, remove, retry } = useSavedDetails();
  if (!records) return <section className="account-section"><SavedDetailsStatus error={error} retry={retry} /></section>;
  return <>
    <DetailSection type={ADDRESS} records={records.addresses} onSaved={save} onRemoved={remove} notify={notify} />
    <DetailSection type={PRESCRIPTION} records={records.prescriptions} onSaved={save} onRemoved={remove} notify={notify} />
  </>;
}
