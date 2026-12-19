import React, { useImperativeHandle, useLayoutEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Check, Truck } from 'lucide-react';
import { useOutletContext } from 'react-router-dom';
import { Credits, Crumbs, FrameImage } from './CatalogPages';
import { frameName, formatCredits, request } from './api';
import { AddressSummary, DetailForm, hasPD, SavedDetailsStatus, useSavedDetails } from './SavedDetails';

const STEPS = ['Delivery', 'Lenses & wearers', 'Review'];
const NO_PRESCRIPTION = 'none';
const dateFormat = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata' });

export function deliveryWindow(earliest, latest) {
  if (!earliest || !latest) return '';
  const start = new Date(earliest);
  const end = new Date(latest);
  return start.getTime() === end.getTime() ? dateFormat.format(start) : dateFormat.formatRange(start, end);
}

function DeliveryChoices({ records, addressId, setAddress, editor, setEditor, save, notify }) {
  return <section className="checkout-panel">
    <h2>Where should we deliver?</h2>
    {records.addresses.length > 0 && <fieldset className="checkout-options">
      <legend className="detail-legend">Choose a saved address</legend>
      {records.addresses.map((address) => <label className="checkout-option" key={address.id}>
        <input type="radio" name="address" value={address.id} checked={addressId === address.id} onChange={() => setAddress(address.id)} />
        <span><strong>{address.label}</strong><AddressSummary address={address} /></span>
      </label>)}
    </fieldset>}
    {editor ? <DetailForm type="addresses" onCancel={() => setEditor(null)} onSaved={(address) => {
      save('addresses', address);
      setAddress(address.id);
      setEditor(null);
      notify('Address saved');
    }} /> : <button className="secondary" onClick={() => setEditor({})}>Add address</button>}
  </section>;
}

function PairOptions({ slot, choice, lenses, prescriptions, editor, setEditor, update, save, notify }) {
  const lens = lenses.find(({ code }) => code === choice.lens_code);

  function selectPrescription(id) {
    if (id === 'new') {
      setEditor({ key: slot.key });
      return;
    }
    const saved = prescriptions.find(({ id: recordId }) => recordId === id);
    if (saved && !hasPD(saved)) {
      setEditor({ key: slot.key, record: saved });
      return;
    }
    setEditor(null);
    update({ prescription: id });
  }

  return <article className="checkout-pair">
    <div className="checkout-pair-header">
      <div className="cart-image frame-media"><FrameImage product={slot.item} /></div>
      <div><h3>{frameName(slot.item)}</h3><span className="match-note">SKU {slot.item.sku}{slot.item.quantity > 1 && ` · Pair ${slot.number} of ${slot.item.quantity}`}</span></div>
    </div>
    <div className="detail-grid">
      <label>Lens for pair {slot.position}
        <select value={choice.lens_code} onChange={(event) => update({ lens_code: event.target.value })}>
          {lenses.map((option) => <option key={option.code} value={option.code}>
            {option.name}{option.credits ? ` (+${formatCredits(option.credits)} credits)` : ' (included)'}
          </option>)}
        </select>
      </label>
      <label>Who is pair {slot.position} for?
        <select disabled={!!editor} value={editor?.key === slot.key ? (editor.record?.id || 'new')
            : choice.prescription === NO_PRESCRIPTION || prescriptions.some(({ id }) => id === choice.prescription) ? choice.prescription : ''}
          onChange={(event) => selectPrescription(event.target.value)}>
          <option value="" disabled>Choose a prescription option</option>
          <option value={NO_PRESCRIPTION}>No prescription · non-prescription lenses</option>
          {prescriptions.map((record) => <option key={record.id} value={record.id}>{record.name}{hasPD(record) ? '' : ' · Add PD'}</option>)}
          <option value="new">Add a new wearer…</option>
        </select>
      </label>
    </div>
    <p className="match-note">{lens.description}</p>
    {!editor && <button type="button" className="text-button" onClick={() => setEditor({ key: slot.key })}>Add a new wearer</button>}
    {editor?.key === slot.key && <DetailForm key={editor.record?.id || 'new'} type="prescriptions" forCheckout record={editor.record}
      onCancel={() => setEditor(null)} onSaved={(record) => {
        save('prescriptions', record);
        update({ prescription: record.id });
        setEditor(null);
        notify('Prescription saved');
      }} />}
  </article>;
}

function ReviewedOrder({ quote, slots, goTo, busy }) {
  return <section className="checkout-panel">
    <h2>Review your order</h2>
    <div className="checkout-delivery">
      <Truck size={21} aria-hidden="true" />
      <div>
        <strong>Estimated delivery {deliveryWindow(quote.delivery.earliest, quote.delivery.latest)}</strong>
        <AddressSummary address={quote.shipping_address} />
        <span className="match-note">Includes lens preparation and delivery on business days.</span>
      </div>
      <button className="text-button" disabled={busy} onClick={() => goTo(0)}>Edit delivery</button>
    </div>
    <ul className="checkout-review-list">
      {quote.pairs.map((pair) => {
        const slot = slots.find(({ key }) => key === `${pair.sku}:${pair.pair_number}`);
        return <li key={slot.key}>
          <div className="cart-image frame-media"><FrameImage product={slot.item} /></div>
          <div>
            <strong>{frameName(slot.item)}{slot.item.quantity > 1 && ` · Pair ${slot.number}`}</strong>
            <div className="match-note">{pair.lens_name} · {pair.prescription?.name || 'No prescription'}</div>
          </div>
          <Credits value={slot.item.price_credits + pair.lens_credits} />
        </li>;
      })}
    </ul>
    <button className="text-button" disabled={busy} onClick={() => goTo(1)}>Edit lenses and wearers</button>
  </section>;
}

export function CheckoutSetup({ review, busy, placeOrder, notify, cancelCheckout }) {
  const contacts = useSavedDetails();
  const { checkoutControls, setCheckoutShortcuts } = useOutletContext();
  const submitting = useRef(false);
  const lensOptions = review.lens_options;
  const slots = review.cart.items.flatMap((item) => Array.from({ length: item.quantity }, (_, index) => ({
    item, key: `${item.sku}:${index + 1}`, number: index + 1,
  }))).map((slot, index) => ({ ...slot, position: index + 1 }));
  const initialConfiguration = review.configuration;
  const [step, setStep] = useState(review.quote ? 2 : 0);
  const [address, setAddress] = useState(initialConfiguration?.address_id ?? null);
  const [editor, setEditor] = useState(null);
  const [choices, setChoices] = useState(() => Object.fromEntries(
    (initialConfiguration?.pairs ?? []).map((pair) => [`${pair.sku}:${pair.pair_number}`, {
      lens_code: pair.lens_code, prescription: pair.prescription_id ?? NO_PRESCRIPTION,
    }]),
  ));
  const [quote, setQuote] = useState(review.quote ?? null);
  const [quoting, setQuoting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState(review.review_error || '');
  const headings = useRef(null);
  const addressId = contacts.records?.addresses.some((record) => record.id === address)
    ? address : contacts.records?.addresses[0]?.id;
  const choiceFor = (slot) => choices[slot.key] || {
    lens_code: 'standard', prescription: slot.item.category === 'sunglasses' ? NO_PRESCRIPTION : '',
  };
  const lensCredits = slots.reduce((sum, slot) => sum + lensOptions.find(({ code }) => code === choiceFor(slot).lens_code).credits, 0);
  const frameCredits = quote?.frame_credits ?? review.cart.total_credits;
  const total = quote?.total_credits ?? (frameCredits + lensCredits);
  const available = quote?.balance_credits ?? review.balance_credits;
  const configured = slots.every((slot) => {
    const id = choiceFor(slot).prescription;
    return id === NO_PRESCRIPTION || contacts.records?.prescriptions.some((record) => record.id === id && hasPD(record));
  });
  const ready = Boolean(contacts.records);
  const canContinue = ready && step === 0 && Boolean(addressId) && !editor && !busy && !cancelling;
  const canReview = ready && step === 1 && configured && !editor && !quoting && !busy && !cancelling;
  const canAddAddress = ready && step === 0 && !editor && !busy && !cancelling;
  const canPay = ready && step === 2 && Boolean(quote) && !busy && !cancelling && available >= total;
  const shortOnCredits = step === 2 && available < total;
  const canEdit = ready && step > 0 && !quoting && !busy && !cancelling;

  useLayoutEffect(() => {
    setCheckoutShortcuts({ step, canContinue, canReview, canAddAddress, shortOnCredits, canEdit });
    return () => setCheckoutShortcuts(null);
  }, [setCheckoutShortcuts, step, canContinue, canReview, canAddAddress, shortOnCredits, canEdit]);

  async function goTo(next) {
    setError('');
    if (next < 2 && quote) {
      setQuoting(true);
      try {
        const result = await request(`/api/checkout/quote/${quote.checkout_id}`, { method: 'DELETE' });
        if (result.checkout_epoch !== review.checkout_epoch) {
          throw new Error('Checkout was cancelled. Start again from your bag.');
        }
        setQuote(null);
      } catch (failure) {
        setError(failure.message);
        return;
      } finally {
        setQuoting(false);
      }
    }
    setEditor(null);
    setStep(next);
    headings.current?.focus();
  }

  async function cancel() {
    setCancelling(true);
    setError('');
    try {
      await cancelCheckout();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setCancelling(false);
    }
  }

  async function getQuote() {
    setQuoting(true);
    setError('');
    const configuration = {
      address_id: addressId,
      pairs: slots.map((slot) => {
        const choice = choiceFor(slot);
        return { sku: slot.item.sku, pair_number: slot.number, lens_code: choice.lens_code,
          prescription_id: choice.prescription === NO_PRESCRIPTION ? null : choice.prescription };
      }),
    };
    try {
      const result = await request('/api/checkout/quote', {
        method: 'POST', body: { revision: review.revision, configuration, checkout_epoch: review.checkout_epoch },
      });
      setQuote({ ...result, configuration });
      goTo(2);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setQuoting(false);
    }
  }

  async function confirm(event) {
    if (!event.nativeEvent.isTrusted) return;
    if (busy || quoting || cancelling || submitting.current || step !== 2 || !quote) return null;
    if (available < total) return { message: 'You do not have enough app credits for this order.' };
    submitting.current = true;
    setError('');
    try {
      return await placeOrder({ revision: review.revision, configuration: quote.configuration,
        quote_revision: quote.quote_revision, request_id: quote.checkout_id });
    } catch (failure) {
      setError(failure.message);
      return { message: failure.message };
    } finally {
      submitting.current = false;
    }
  }

  useImperativeHandle(checkoutControls, () => ({
    continueToLenses: canContinue ? () => goTo(1) : undefined,
    reviewOrder: canReview ? getQuote : undefined,
    addAddress: canAddAddress ? () => setEditor({}) : undefined,
    editDelivery: canEdit ? () => goTo(0) : undefined,
    editLenses: canEdit && step === 2 ? () => goTo(1) : undefined,
  }));

  return <div className="store-page">
    <Crumbs items={[[ 'Your bag', '/bag' ], ['Checkout']]} />
    <header className="page-heading"><h1 tabIndex={-1} ref={headings}>Checkout</h1>
      <ol className="checkout-steps" aria-label="Checkout progress">
        {STEPS.map((name, index) => <li key={name} aria-current={index === step ? 'step' : undefined}>
          <span aria-hidden="true">{index < step ? <Check size={14} /> : index + 1}</span>{name}
        </li>)}
      </ol>
    </header>
    {!contacts.records ? <SavedDetailsStatus error={contacts.error} retry={contacts.retry} /> : <div className="purchase-layout">
      {step === 0 && <DeliveryChoices records={contacts.records} addressId={addressId} setAddress={setAddress}
        editor={editor} setEditor={setEditor} save={contacts.save} notify={notify} />}
      {step === 1 && <section className="checkout-panel" inert={quoting || undefined}>
        <h2>Choose lenses and wearers</h2>
        <p>Select a lens and a wearer’s prescription for each pair, or choose non-prescription lenses.</p>
        {slots.map((slot) => <PairOptions key={slot.key} slot={slot} choice={choiceFor(slot)} lenses={lensOptions}
          prescriptions={contacts.records.prescriptions} editor={editor} setEditor={setEditor} save={contacts.save} notify={notify}
          update={(change) => setChoices((current) => ({ ...current, [slot.key]: { ...choiceFor(slot), ...change } }))} />)}
        {slots.length > 1 && choiceFor(slots[0]).prescription && !editor && <button className="text-button" type="button"
          onClick={() => setChoices(Object.fromEntries(slots.map((slot) => [slot.key, choiceFor(slots[0])])))}>Use pair 1 choices for every pair</button>}
      </section>}
      {step === 2 && <ReviewedOrder quote={quote} slots={slots} goTo={goTo} busy={busy || quoting || cancelling} />}
      <aside className="purchase-summary">
        <h2>Order summary</h2>
        <p className="cart-total">Frames <Credits value={frameCredits} /></p>
        <p className="cart-total">Lens upgrades <Credits value={lensCredits} /></p>
        <p className="cart-total checkout-total">Order total <Credits value={total} /></p>
        <p className="cart-total">Available balance <Credits value={available} /></p>
        {available < total && <p className="status error">You do not have enough app credits for this order.</p>}
        {error && <p className="status error" role="alert">{error}</p>}
        {step === 0 && <button className="primary" disabled={!canContinue} onClick={() => goTo(1)}>Continue to lenses <ArrowRight size={17} /></button>}
        {step === 1 && <button className="primary" disabled={!canReview}
          onClick={getQuote}>{quoting ? 'Preparing your order…' : 'Review order'} <ArrowRight size={17} /></button>}
        {step === 2 && <button className="primary" disabled={!canPay}
          onClick={confirm}>{busy ? 'Placing order…' : 'Place order with credits'}</button>}
        {step > 0 ? <button className="text-button" disabled={busy || quoting || cancelling} onClick={() => goTo(step - 1)}>
          <ArrowLeft size={16} /> {step === 1 ? 'Back to delivery' : 'Back to lenses'}
        </button> : null}
        <button className="text-button" disabled={busy || quoting || cancelling} onClick={cancel}>Cancel checkout</button>
      </aside>
    </div>}
  </div>;
}
