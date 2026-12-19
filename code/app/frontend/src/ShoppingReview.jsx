import React, { useState } from 'react';
import { Link, Navigate, useLoaderData, useLocation, useNavigate, useOutletContext, useParams } from 'react-router-dom';
import { SignIn } from './AccountPages';
import { Crumbs } from './CatalogPages';
import { DetailForm } from './SavedDetails';
import { request } from './api';

function ReviewLayout({ title, back = '/account', children }) {
  const backLabel = back === '/checkout' ? 'Checkout' : back === '/bag' ? 'Your bag' : 'Your account';
  return <div className="store-page">
    <Crumbs items={[[backLabel, back], [title]]} />
    <header className="page-heading"><h1>{title}</h1></header>
    {children}
  </div>;
}

function ActiveReview({ action }) {
  const { notify, contactReview } = useOutletContext();
  const navigate = useNavigate();
  const { state } = useLocation();
  const [discarding, setDiscarding] = useState(false);
  const [issue, setIssue] = useState('');
  const address = action.kind === 'address';
  const path = `/api/shopping-actions/${action.action_id}`;
  const back = state?.returnTo || '/account';

  async function discard() {
    setDiscarding(true);
    setIssue('');
    try {
      await request(path, { method: 'DELETE' });
      navigate(back, { replace: true });
    } catch (failure) {
      setIssue(failure.message);
      setDiscarding(false);
    }
  }

  const title = address ? (action.editing ? 'Edit delivery address' : 'Add delivery address') : 'Add prescription';
  return <ReviewLayout title={title} back={back}>
    <section className="checkout-panel shopping-review-contact" inert={discarding || undefined}>
      {issue && <p className="status error" role="alert">{issue}</p>}
      <DetailForm type={address ? 'addresses' : 'prescriptions'} draft={action.draft} correctedFields={action.corrected_fields}
        reviewHandle={discarding ? undefined : contactReview} onCancel={discard}
        confirmDraft={(body) => request(`${path}/confirm`, { method: 'POST', body })}
        onSaved={() => {
          notify(address ? 'Address saved' : 'Prescription saved');
          navigate(back, { replace: true });
        }} />
    </section>
  </ReviewLayout>;
}

export function ShoppingReview() {
  const action = useLoaderData();
  const { actionId } = useParams();
  if (!action) return <SignIn title="Confirm your details" returnTo={`/review/${actionId}`} message="Sign in to continue." />;
  if (action.kind === 'checkout') {
    return <Navigate replace to={action.order_id ? `/orders/${action.order_id}` : '/bag'} />;
  }
  if (action.status === 'pending') return <ActiveReview key={action.action_id} action={action} />;
  const completed = action.status === 'completed';
  return <ReviewLayout title={completed ? (action.order_id ? 'Order placed' : 'Details saved') : 'Review cancelled'}>
    <section className="empty-state">
      {action.order_id ? <Link className="primary" to={`/orders/${action.order_id}`}>View order</Link>
        : <Link className="primary" to="/account">Back to your account</Link>}
    </section>
  </ReviewLayout>;
}
