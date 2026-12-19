import React from 'react';
import { Link, useLoaderData } from 'react-router-dom';
import { SignIn } from './AccountPages';
import { Crumbs, FrameImage } from './CatalogPages';
import { frameName } from './api';
import { tryOnPath } from './storeRoutes';

export function TryOnPage() {
  const { result, selected, skus } = useLoaderData();
  if (!result) return <SignIn title="Try on" returnTo={tryOnPath(selected)} message="Sign in to try on the selected frames." browserHint />;
  return <div className="store-page">
    <Crumbs items={[[ 'Try on' ]]} />
    <header className="page-heading">
      <h1>Try on</h1>
      {result?.portrait_ready && <p>Compare frames on the same portrait. Fit is approximate.</p>}
    </header>
    {!result.portrait_ready && result.items.some((item) => item.available) ? <section className="empty-state">
      <h2>{result.needs_photo_preparation ? 'Prepare your saved photo with AI' : 'Upload a front-facing photo'}</h2>
      {result.items.some((item) => item.category === 'sunglasses') &&
        <p>{result.items.find((item) => item.category === 'sunglasses').reason}</p>}
      <Link className="primary" to="/account">{result.needs_photo_preparation ? 'Prepare photo with AI' : 'Upload photo'}</Link>
    </section> : <>
      <section className="tryon-list" aria-label="Try-on results">
        {result.items.map((item) => <article key={item.sku} className="product-card">
          {item.preview_url ? <div className="tryon-portrait">
            <img src={item.preview_url} alt={`Your portrait wearing ${frameName(item)}`} />
          </div> : <div className="product-image frame-media"><FrameImage product={item} /></div>}
          <div className="product-info">
            <Link className="product-title" to={`/products/${item.sku}`}>{frameName(item)}</Link>
            {!item.available && <span className="match-note">{item.reason || 'Try-on preview unavailable for this frame.'}</span>}
          </div>
        </article>)}
      </section>
      <div className="tryon-actions">
        <Link className="secondary" to={tryOnPath(skus)}>Compare sample frames</Link>
        <Link className="text-button" to="/shop">Browse more frames</Link>
        <Link className="text-button" to="/account">Manage portrait</Link>
      </div>
    </>}
  </div>;
}
