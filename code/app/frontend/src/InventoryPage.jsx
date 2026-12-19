import React, { useEffect, useState } from 'react';
import { Link, useOutletContext, useSearchParams } from 'react-router-dom';
import { Crumbs, StockStatus } from './CatalogPages';
import { SignIn } from './AccountPages';
import { frameName, request } from './api';

const dateTime = new Intl.DateTimeFormat('en-IN', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata',
});

function StockEditor({ item, onSave, reload, notify }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function submit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const updated = await request(`/api/inventory/${item.sku}`, { method: 'PUT', body: {
        stock_quantity: Number(form.get('stock_quantity')),
        expected_stock_quantity: item.stock_quantity,
        restock_on: form.get('restock_on') || null,
        expected_restock_on: item.restock_on,
        reason: form.get('reason'),
      } });
      onSave(updated);
      event.target.reset();
      notify('Inventory saved');
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }

  return <div className="purchase-layout">
    <section className="checkout-panel">
      <h2>{frameName(item)} · SKU {item.sku}</h2>
      <StockStatus frame={item} />
      <form className="saved-details-form" onSubmit={submit}>
        <div className="detail-grid">
          <label>Units on hand<input name="stock_quantity" type="number" min="0" max="1000000" step="1" defaultValue={item.stock_quantity} required /></label>
          <label>Expected restock (optional)<input name="restock_on" type="date" defaultValue={item.restock_on || ''} /></label>
        </div>
        <label>Reason<input name="reason" placeholder="Stock received, stocktake, or damage" maxLength={180} required /></label>
        {error && <p className="status error" role="alert">{error.message}</p>}
        <div className="detail-actions">
          <button className="primary" disabled={busy}>{busy ? 'Saving…' : 'Save stock'}</button>
          {error?.status === 409 && <button className="secondary" type="button" onClick={reload}>Reload stock</button>}
          <Link className="text-button" to={`/products/${item.sku}`}>View product</Link>
        </div>
      </form>
    </section>
    <section className="account-section">
      <h2>Recent stock transactions</h2>
      {item.transactions.length ? <ul className="stock-ledger">
        {item.transactions.map((transaction) => <li key={transaction.id}>
          <div><strong>{transaction.reason}</strong>
            <small>{dateTime.format(new Date(transaction.created_at))}</small>
            {transaction.order_id && <small>Order {transaction.order_id.slice(0, 8)}</small>}
          </div>
          <span>{new Intl.NumberFormat('en-IN', { signDisplay: 'always' }).format(transaction.quantity_delta)} units</span>
        </li>)}
      </ul> : <p>No stock transactions for this SKU yet.</p>}
    </section>
  </div>;
}

function OwnerInventory({ notify }) {
  const [params, setParams] = useSearchParams();
  const sku = params.get('sku') || '';
  const [loadState, setLoadState] = useState(null);
  const [attempt, setAttempt] = useState(0);

  function reload() {
    setLoadState(null);
    setAttempt((value) => value + 1);
  }

  useEffect(() => {
    if (!sku) return;
    if (!/^[1-9][0-9]{0,9}$/.test(sku) || Number(sku) > 2147483647) {
      setLoadState({ sku, error: 'Enter a valid SKU number.' });
      return;
    }
    const controller = new AbortController();
    request(`/api/inventory/${sku}`, { signal: controller.signal })
      .then((item) => setLoadState({ sku, item }))
      .catch((error) => { if (error.name !== 'AbortError') setLoadState({ sku, error: error.message }); });
    return () => controller.abort();
  }, [sku, attempt]);

  const current = loadState?.sku === sku ? loadState : null;
  return <div className="store-page">
    <Crumbs items={[[ 'Your account', '/account' ], ['Inventory']]} />
    <header className="page-heading"><h1>Inventory</h1></header>
    <form className="inventory-lookup saved-details-form" key={sku} onSubmit={(event) => {
      event.preventDefault();
      const value = new FormData(event.currentTarget).get('sku').trim();
      if (value === sku) reload();
      else setParams({ sku: value });
    }}>
      <label>SKU<input name="sku" defaultValue={sku} inputMode="numeric" pattern="[1-9][0-9]{0,9}" required /></label>
      <button className="secondary">Look up SKU</button>
    </form>
    {sku && !current && <p role="status">Loading stock…</p>}
    {current?.error && <p className="status error" role="alert">{current.error}</p>}
    {current?.item && <StockEditor key={sku} item={current.item} onSave={(item) => setLoadState({ sku, item })} reload={reload} notify={notify} />}
  </div>;
}

export function InventoryPage() {
  const { user, notify } = useOutletContext();
  if (!user) return <SignIn title="Inventory" returnTo="/inventory" message="Sign in to manage store inventory." />;
  if (user.role !== 'owner') return <div className="store-page"><header className="page-heading"><h1>Inventory</h1></header>
    <p>Inventory management is available to the store owner.</p><Link className="secondary" to="/account">Back to account</Link>
  </div>;
  return <OwnerInventory key={user.id} notify={notify} />;
}
