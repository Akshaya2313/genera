import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Activity, ArrowDownLeft, ArrowRight, Bell, BookOpen, Check, CheckCircle2, ChevronDown, CircleHelp, Clock3, FileText, Filter, Heart, HeartHandshake, Home, LogOut, Menu, Plus, Search, Settings, ShieldCheck, Sparkles, Upload, Users, WalletCards, X, Zap } from 'lucide-react'
import './style.css'

const categories = ['all', 'electricity', 'medical', 'education', 'water', 'other']
const API_BASE_URL = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '')
const money = (value) => new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: Number.isInteger(value) ? 0 : 2, maximumFractionDigits: 2 }).format(value || 0)

function App() {
  const [token, setToken] = useState(sessionStorage.getItem('genera-token') || '')
  const [user, setUser] = useState(null)
  const [mode, setMode] = useState('login')
  const [form, setForm] = useState({ name: '', email: '', password: '', role: 'donor' })
  const [view, setView] = useState('discover')
  const [bills, setBills] = useState([])
  const [payments, setPayments] = useState([])
  const [notifications, setNotifications] = useState([])
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('all')
  const [toast, setToast] = useState('')
  const [loading, setLoading] = useState(false)
  const [authError, setAuthError] = useState('')
  const [mobileOpen, setMobileOpen] = useState(false)
  const [showUpload, setShowUpload] = useState(false)
  const [showProfile, setShowProfile] = useState(false)

  async function api(path, options = {}) {
    const headers = { ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }), ...(token ? { Authorization: `Bearer ${token}` } : {}), ...options.headers }
    const response = await fetch(`${API_BASE_URL}${path}`, { ...options, headers })
    const data = response.status === 204 ? null : await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(data.detail || 'Something went wrong. Please try again.')
    return data
  }

  async function refresh(nextView = view) {
    if (!token || !user) return
    try {
      const [nextBills, nextPayments, nextNotifications] = await Promise.all([
        user.role === 'admin' ? api('/api/admin/bills') : nextView === 'for-you' && user.role === 'donor' ? api('/api/recommendations') : api(`/api/bills?search=${encodeURIComponent(search)}&category=${category}`),
        api('/api/payments/history'), api('/api/notifications'),
      ])
      setBills(nextBills); setPayments(nextPayments); setNotifications(nextNotifications)
    } catch (error) { notify(error.message) }
  }

  function notify(message) { setToast(message); window.setTimeout(() => setToast(''), 3500) }
  function navigate(nextView) { setView(nextView); setMobileOpen(false) }

  useEffect(() => {
    if (!token) return
    api('/api/auth/me').then(setUser).catch(() => { sessionStorage.removeItem('genera-token'); setToken('') })
  }, [token])
  useEffect(() => { refresh() }, [user, view, category])

  async function authenticate(event) {
    event.preventDefault(); setLoading(true); setAuthError('')
    try {
      const result = await api(`/api/auth/${mode === 'register' ? 'register' : 'login'}`, { method: 'POST', body: JSON.stringify(form) })
      if (result.verification_required) {
        const code = window.prompt('Enter the 6-digit verification code sent to your email:')
        if (code) {
          try {
            const verified = await api('/api/auth/verify-email', { method: 'POST', body: JSON.stringify({ email: form.email, code }) })
            sessionStorage.setItem('genera-token', verified.token); setUser(verified.user); setToken(verified.token)
            setView(verified.user.role === 'uploader' ? 'my-bills' : 'discover')
            notify('Email verified successfully.')
          } catch (error) { setAuthError(error.message) }
        } else {
          setAuthError('Verification is required. Use the verification code sent to your email.')
        }
        setLoading(false)
        return
      }
      sessionStorage.setItem('genera-token', result.token); setUser(result.user); setToken(result.token)
      setView(result.user.role === 'uploader' ? 'my-bills' : result.user.role === 'admin' ? 'review' : 'discover')
    } catch (error) {
      if (mode === 'login') setAuthError('Wrong email or password. Forgot your password?')
      else setAuthError(error.message)
    } finally { setLoading(false) }
  }

  async function sponsor(bill) {
    if (!window.confirm(`Continue to Razorpay test checkout for ${money(bill.amount)}? No real money will be charged.`)) return
    try {
      const order = await api('/api/payments/create-order', {
        method: 'POST',
        body: JSON.stringify({ bill_id: bill.id }),
      })
      if (!window.Razorpay) throw new Error('Razorpay checkout could not load. Check your network connection.')
      const checkout = new window.Razorpay({
        key: order.key,
        amount: order.amount,
        currency: order.currency,
        name: 'GENERA',
        description: order.description,
        order_id: order.order_id,
        prefill: { name: user.name, email: user.email },
        notes: { bill_id: String(bill.id) },
        theme: { color: '#4c7f5a' },
        handler: async (response) => {
          try {
            await api('/api/payments/verify', {
              method: 'POST',
              body: JSON.stringify({
                razorpay_order_id: response.razorpay_order_id,
                razorpay_payment_id: response.razorpay_payment_id,
                razorpay_signature: response.razorpay_signature,
              }),
            })
            notify('Payment verified successfully. Thank you.')
            refresh()
          } catch (error) { notify(error.message) }
        },
        modal: { ondismiss: () => notify('Payment cancelled. No payment was completed.') },
      })
      checkout.on('payment.failed', (response) => {
        notify(response.error?.description || 'Payment failed. Please try again.')
      })
      checkout.open()
    } catch (error) { notify(error.message) }
  }

  async function review(bill, action) {
    try { await api(`/api/admin/bills/${bill.id}/${action}`, { method: 'PATCH', body: JSON.stringify({}) }); notify(`Bill ${action === 'approve' ? 'approved' : 'returned'} for review.`); refresh() }
    catch (error) { notify(error.message) }
  }

  async function openDocument(bill) {
    const preview = window.open('about:blank', '_blank')
    if (!preview) { notify('Allow popups to preview bill documents.'); return }
    preview.opener = null
    try {
      const response = await fetch(`${API_BASE_URL}${bill.file_url}`, { headers: { Authorization: `Bearer ${token}` } })
      if (!response.ok) throw new Error('Could not open this bill document.')
      const url = URL.createObjectURL(await response.blob())
      preview.location.replace(url)
      window.setTimeout(() => URL.revokeObjectURL(url), 60000)
    } catch (error) { preview.close(); notify(error.message) }
  }

  async function saveProfile(event) {
    event.preventDefault()
    try {
      const name = new FormData(event.currentTarget).get('name')
      const preferences = [...event.currentTarget.querySelectorAll('input[name="preference"]:checked')].map((input) => input.value)
      const updated = await api('/api/profile', { method: 'PUT', body: JSON.stringify({ name, preferences }) })
      setUser(updated); setShowProfile(false); notify('Profile saved.')
    } catch (error) { notify(error.message) }
  }

  const signOut = () => {
    sessionStorage.removeItem('genera-token')
    setToken('')
    setUser(null)
    setBills([])
    setPayments([])
    setNotifications([])
    setMode('login')
    setForm({ name: '', email: '', password: '', role: 'donor' })
    setView('discover')
    setMobileOpen(false)
    setShowUpload(false)
    setShowProfile(false)
    setToast('')
    setAuthError('')
  }

  if (!token || !user) return <>
    <AuthScreen form={form} setForm={(nextForm) => { setForm(nextForm); setAuthError('') }} mode={mode} setMode={(nextMode) => { setMode(nextMode); setAuthError('') }} authError={authError} onSubmit={authenticate} loading={loading} onForgot={async () => {
    if (!form.email) { setAuthError('Enter your email first, then choose Forgot password.'); return }
    try {
      await api('/api/auth/forgot-password', { method: 'POST', body: JSON.stringify({ email: form.email }) })
      const code = window.prompt('Enter the 6-digit password reset code sent to your email:')
      if (!code) return
      const password = window.prompt('Enter a new password with at least 10 characters:')
      if (!password) return
      await api('/api/auth/reset-password', { method: 'POST', body: JSON.stringify({ email: form.email, code, password }) })
      setAuthError('Password updated. Sign in with your new password.')
    } catch (error) { setAuthError(error.message) }
    }} />
    {mode === 'register' && authError && <div className="auth-feedback" role="alert">{authError}</div>}
  </>

  const donor = user.role === 'donor'
  const admin = user.role === 'admin'
  const pendingCount = bills.filter((bill) => bill.status === 'pending_review').length
  const sponsoredTotal = payments.reduce((sum, payment) => sum + payment.amount, 0)
  const visibleBills = bills.filter((bill) => `${bill.provider} ${bill.description} ${bill.category}`.toLowerCase().includes(search.toLowerCase()))

  return <div className="app-shell">
    <aside className={`sidebar ${mobileOpen ? 'sidebar-open' : ''}`}>
      <div className="sidebar-header"><a className="brand" href="#home" onClick={(event) => { event.preventDefault(); navigate('discover') }}><span className="brand-mark"><HeartHandshake size={20} /></span><span>GENERA<small>GOOD FINDS A WAY</small></span></a><button className="icon-button sidebar-close" onClick={() => setMobileOpen(false)} aria-label="Close sidebar"><X size={18} /></button></div>
      <div className="workspace-label">YOUR SPACE</div>
      <nav className="nav-list">
        {!admin && <>
          {donor && <><NavButton icon={Home} label="Discover bills" active={view === 'discover'} onClick={() => navigate('discover')} /><NavButton icon={Sparkles} label="For you" active={view === 'for-you'} onClick={() => navigate('for-you')} /></>}
          {!donor && <NavButton icon={Upload} label="Upload Bill" active={showUpload} onClick={() => { setMobileOpen(false); setShowUpload(true) }} />}
          <NavButton icon={FileText} label={donor ? 'Payment history' : 'My bills'} active={view === 'my-bills'} onClick={() => navigate('my-bills')} />
        </>}
        {admin && <NavButton icon={ShieldCheck} label="Review queue" active={view === 'review'} onClick={() => navigate('review')} badge={pendingCount} />}
        <NavButton icon={Bell} label="Notifications" active={view === 'notifications'} onClick={() => navigate('notifications')} badge={notifications.filter((n) => !n.is_read).length} />
      </nav>
      <div className="sidebar-bottom"><div className="impact-note"><span className="impact-icon"><Heart size={16} /></span><div><strong>Small acts add up.</strong><p>{money(sponsoredTotal)} moved through your generosity.</p></div></div><button className="user-menu" onClick={() => { setForm({ ...form, name: user.name }); setShowProfile(true); setMobileOpen(false) }}><span className="avatar">{user.name.slice(0, 1).toUpperCase()}</span><span className="user-info"><strong>{user.name}</strong><small>{user.role}</small></span><ChevronDown size={16} /></button><button className="sidebar-logout" onClick={signOut}><LogOut size={17} /><span>Log out</span></button></div>
    </aside>
    <main className="main-area">
      <header className="topbar"><button className="icon-button mobile-menu" onClick={() => setMobileOpen(true)} aria-label="Open sidebar" aria-expanded={mobileOpen}><Menu size={19} /></button><div className="crumb">Community <span>/</span> <b>{viewLabel(view, user.role)}</b></div><div className="top-actions"><button className="icon-button notification-button" aria-label="Notifications" onClick={() => navigate('notifications')}><Bell size={18} />{notifications.some((n) => !n.is_read) && <i />}</button><button className="help-button" onClick={() => notify('GENERA support: hello@genera.community')}><CircleHelp size={17} /> <span>Help</span></button></div></header>
      <section className="page-content">
        {view === 'discover' && donor && <><div className="welcome-row"><div><div className="eyebrow">A LITTLE GOOD GOES A LONG WAY</div><h1>Make a difference,<br /><em>one bill at a time.</em></h1><p className="lede">Every verified bill is a real person waiting for a hand up.</p></div><div className="welcome-art"><div className="orbit orbit-a"/><div className="orbit orbit-b"/><span className="art-heart"><HeartHandshake size={47} strokeWidth={1.4} /></span><span className="art-spark"><Sparkles size={16} /></span><span className="art-check"><Check size={18} /></span></div></div>
          <div className="impact-strip"><div><span className="stat-icon coral"><Heart size={17} /></span><div><strong>{money(sponsoredTotal)}</strong><small>you've given</small></div></div><div><span className="stat-icon green"><Users size={17} /></span><div><strong>{payments.length}</strong><small>bills supported</small></div></div><div className="strip-message"><span className="mini-avatar">G</span><p>Your kindness has a ripple effect.<br /><b>Keep it going.</b></p><ArrowDownLeft size={17} /></div></div>
          <div className="section-heading"><div><span className="eyebrow">THE COMMUNITY NEEDS YOU</span><h2>Verified bills</h2></div><div className="section-actions"><div className="search-box"><Search size={16} /><input placeholder="Search bills" value={search} onChange={(e) => setSearch(e.target.value)} /><kbd>⌘ K</kbd></div><select className="filter-select" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Filter by category"><option value="all">All categories</option>{categories.slice(1).map((item) => <option key={item} value={item}>{capitalize(item)}</option>)}</select><button className="icon-button filter-button" onClick={() => setCategory('all')} aria-label="Clear filters"><Filter size={17} /></button></div></div>
          <BillGrid bills={visibleBills} onSponsor={sponsor} loading={loading} />
        </>}
        {view === 'for-you' && donor && <><PageTitle eyebrow="A LITTLE MORE PERSONAL" title="Picked for you" body="A few causes close to your heart, based on the ways you've given." /><BillGrid bills={visibleBills} onSponsor={sponsor} loading={loading} /></>}
        {view === 'my-bills' && <><PageTitle eyebrow="YOUR GENERA ACTIVITY" title={donor ? 'Your giving' : 'Your bills'} body={donor ? 'Every sponsorship matters. Here is your history.' : 'Track each bill from upload to sponsorship.'} /><div className="summary-row"><Summary icon={WalletCards} label="Total sponsored" value={money(sponsoredTotal)} /><Summary icon={CheckCircle2} label="Completed" value={payments.filter((item) => item.status === 'captured').length} /><Summary icon={Clock3} label="In review" value={bills.filter((b) => b.status === 'pending_review').length} /></div><div className="activity-list">{(donor ? payments : bills).length ? (donor ? payments : bills).map((item) => <div className="activity-item" key={item.id}><span className="activity-icon"><FileText size={17} /></span><div className="activity-main"><strong>{donor ? `Sponsorship · Bill #${item.bill_id}` : item.provider}</strong><small>{donor ? item.razorpay_payment_id || item.receipt : item.ai_notes}</small></div><span className={`status-pill status-${donor ? item.status : item.status}`}>{donor ? item.status : item.status.replace('_', ' ')}</span><b>{money(item.amount)}</b></div>) : <EmptyState title="Nothing here yet" body="Your activity will show up here." />}</div></>}
        {view === 'review' && admin && <><PageTitle eyebrow="COMMUNITY SAFETY" title="Review queue" body="AI checks help spot issues. Your review makes the final call." /><div className="review-list">{bills.filter((bill) => bill.status === 'pending_review').length ? bills.filter((bill) => bill.status === 'pending_review').map((bill) => <article className="review-card" key={bill.id}><div className="review-top"><span className="category-icon"><CategoryIcon category={bill.category} /></span><span className="status-pill status-pending_review">Needs review</span><span className="review-score"><Sparkles size={14} /> AI signal {Math.round(bill.ai_confidence * 100)}%</span></div><h3>{bill.provider}</h3><p>{bill.category} · due {bill.due_date || 'date not listed'}</p><div className="review-meta"><strong>{money(bill.amount)}</strong><span>{bill.filename}</span><button className="document-link" style={{ gridColumn: '1 / -1', border: 0, background: 'none', color: '#4c7f5a', fontSize: 11, display: 'flex', alignItems: 'center', gap: 6, padding: 0 }} onClick={() => openDocument(bill)}>Review document <ArrowRight size={14} /></button></div><div className="ai-note"><Sparkles size={15} /><span>{bill.ai_notes}</span></div><div className="review-actions"><button className="button-outline" onClick={() => review(bill, 'reject')}>Request changes</button><button className="button-primary" onClick={() => review(bill, 'approve')}><Check size={16} /> Approve bill</button></div></article>) : <EmptyState title="You're all caught up" body="New submissions will appear here." />}</div></>}
        {view === 'notifications' && <><PageTitle eyebrow="YOUR INBOX" title="Notifications" body="The latest updates on your GENERA account." /><div className="activity-list">{notifications.length ? notifications.map((item) => <button className={`notification-item ${item.is_read ? '' : 'unread'}`} key={item.id} onClick={async () => { if (!item.is_read) { await api(`/api/notifications/${item.id}/read`, { method: 'PATCH' }); refresh() } }}><span className="activity-icon"><Bell size={17} /></span><span>{item.message}<small>{new Date(item.created_at).toLocaleDateString()}</small></span>{!item.is_read && <i />}</button>) : <EmptyState title="All quiet for now" body="Updates about your bills and sponsorships will appear here." />}</div></>}
      </section>
    </main>
    {showUpload && <UploadModal close={() => setShowUpload(false)} submit={async (data) => { try { await api('/api/bills', { method: 'POST', body: data }); setShowUpload(false); setView('my-bills'); notify('Bill received. It is now in the review queue.'); refresh('my-bills') } catch (error) { notify(error.message) } }} />}
    {showProfile && <ProfileModal user={user} close={() => setShowProfile(false)} save={saveProfile} />}
    {toast && <div className="toast"><CheckCircle2 size={17} />{toast}<button onClick={() => setToast('')} aria-label="Dismiss"><X size={15} /></button></div>}
  </div>
}

function NavButton({ icon: Icon, label, active, onClick, badge }) { return <button className={`nav-item ${active ? 'nav-active' : ''}`} onClick={onClick}><Icon size={18} /><span>{label}</span>{badge > 0 && <b>{badge}</b>}</button> }
function PageTitle({ eyebrow, title, body }) { return <div className="page-title"><span className="eyebrow">{eyebrow}</span><h1>{title}</h1><p>{body}</p></div> }
function Summary({ icon: Icon, label, value }) { return <div className="summary-item"><span><Icon size={18} /></span><div><small>{label}</small><strong>{value}</strong></div></div> }
function EmptyState({ title, body }) { return <div className="empty-state"><span><HeartHandshake size={25} /></span><h3>{title}</h3><p>{body}</p></div> }
function CategoryIcon({ category }) { const Icon = category === 'electricity' ? Zap : category === 'education' ? BookOpen : category === 'medical' ? Activity : category === 'water' ? ArrowDownLeft : FileText; return <Icon size={19} /> }
function BillGrid({ bills, onSponsor }) {
  if (!bills.length) return <EmptyState title="A little quiet right now" body="Verified bills will show up here as they are approved." />
  return <div className="bill-grid">{bills.map((bill, index) => <article className={`bill-card bill-card-${index % 4}`} key={bill.id}><div className="bill-card-top"><span className={`category-icon category-${bill.category}`}><CategoryIcon category={bill.category} /></span><span className="verified"><ShieldCheck size={14} /> Verified</span><button className="save-button" aria-label="Save bill" onClick={(e) => e.currentTarget.classList.toggle('saved')}><Heart size={17} /></button></div><div className="bill-card-content"><span className="eyebrow">{capitalize(bill.category)} SUPPORT</span><h3>{bill.provider}</h3><p>{bill.description || `Help cover an essential ${bill.category} bill for a community member.`}</p></div><div className="bill-card-bottom"><div><strong>{money(bill.amount)}</strong><small>Due {bill.due_date || 'soon'} · {bill.uploader}</small></div><button className="sponsor-button" onClick={() => onSponsor(bill)} aria-label={`Sponsor ${bill.provider}`}><Heart size={16} /> Give</button></div></article>)}</div>
}
function UploadModal({ close, submit }) {
  const [file, setFile] = useState(null); const [drag, setDrag] = useState(false)
  function send(event) { event.preventDefault(); if (!file) return; const data = new FormData(event.currentTarget); data.set('file', file); submit(data) }
  return <div className="modal-backdrop" onClick={close}><div className="modal" onClick={(e) => e.stopPropagation()}><div className="modal-heading"><div><span className="eyebrow">ASK YOUR COMMUNITY</span><h2>Share a bill</h2></div><button className="icon-button" onClick={close} aria-label="Close"><X size={19} /></button></div><p className="modal-copy">Your details stay private. Only the bill amount, provider and category are shared with donors.</p><form onSubmit={send} className="upload-form"><label className={`drop-zone ${drag ? 'dragging' : ''}`} onDragOver={(e) => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)} onDrop={(e) => { e.preventDefault(); setDrag(false); setFile(e.dataTransfer.files[0]) }}><input type="file" accept=".pdf,.png,.jpg,.jpeg,.webp" onChange={(e) => setFile(e.target.files[0])} required /><span className="drop-icon"><Upload size={19} /></span><strong>{file ? file.name : 'Drop your bill here, or browse'}</strong><small>PDF or image · up to 10 MB</small></label><div className="form-two"><label>Provider<input name="provider" required placeholder="e.g. City Power" minLength="2" /></label><label>Amount due<input name="amount" type="number" min="1" max="1000000" step="0.01" required placeholder="$ 0.00" /></label></div><div className="form-two"><label>Category<select name="category" required>{categories.slice(1).map((category) => <option key={category} value={category}>{capitalize(category)}</option>)}</select></label><label>Due date<input name="due_date" type="date" /></label></div><label>Anything donors should know?<textarea name="description" maxLength="500" rows="3" placeholder="A short note about your situation (optional)" /></label><div className="form-privacy"><ShieldCheck size={16} /> An administrator reviews every bill before it is listed.</div><button className="button-primary submit-button" type="submit"><Upload size={16} /> Send for review</button></form></div></div>
}
function ProfileModal({ user, close, save }) { return <div className="modal-backdrop" onClick={close}><div className="modal profile-modal" onClick={(e) => e.stopPropagation()}><div className="modal-heading"><div><span className="eyebrow">YOUR ACCOUNT</span><h2>Profile & preferences</h2></div><button className="icon-button" onClick={close} aria-label="Close"><X size={19} /></button></div><form onSubmit={save} className="upload-form"><label>Display name<input defaultValue={user.name} name="name" required /></label><label>Email<input value={user.email} disabled /></label>{user.role === 'donor' && <fieldset className="preference-set"><legend>Causes you care about</legend>{categories.slice(1).map((category) => <label key={category}><input type="checkbox" name="preference" value={category} defaultChecked={user.preferences.includes(category)} />{capitalize(category)}</label>)}</fieldset>}<button className="button-primary submit-button" type="submit"><Check size={16} /> Save changes</button></form></div></div> }
function AuthScreen({ form, setForm, mode, setMode, authError, onSubmit, loading, onForgot }) { return <main className="auth-page"><section className="auth-visual"><a className="brand brand-light" href="#"><span className="brand-mark"><HeartHandshake size={20} /></span><span>GENERA<small>GOOD FINDS A WAY</small></span></a><div className="auth-statement"><div className="eyebrow">A COMMUNITY THAT SHOWS UP</div><h1>When we lift<br />each other, <em>we all rise.</em></h1><p>Real bills. Real people. A little generosity that goes a long way.</p><div className="auth-bloom"><div className="bloom-core"><Heart size={32} /></div><span className="bloom-dot dot-one"/><span className="bloom-dot dot-two"/><span className="bloom-dot dot-three"/></div></div><div className="auth-foot"><span>01</span><span>GOOD FINDS A WAY</span><span>EST. FOR EVERYONE</span></div></section><section className="auth-form-side"><div className="auth-form-wrap"><span className="eyebrow">{mode === 'login' ? 'WELCOME BACK' : 'COME ON IN'}</span><h2>{mode === 'login' ? 'Good to see you.' : 'Let’s do some good.'}</h2><p>{mode === 'login' ? 'Sign in and pick up where you left off.' : 'Create an account to join the GENERA community.'}</p><form onSubmit={onSubmit} className="auth-form">{mode === 'register' && <label>Your name<input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required minLength="2" autoComplete="name" /></label>}<label>Email address<input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required autoComplete="email" /></label><label>Password<input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required minLength="10" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} />{mode === 'register' && <small>Use at least 10 characters.</small>}</label>{mode === 'login' && authError && <div className="auth-error" role="alert"><strong>Couldn’t sign you in.</strong><span>{authError}</span>{authError.startsWith('Wrong email') && <button type="button" onClick={onForgot}>Forgot password?</button>}</div>}{mode === 'register' && <fieldset className="role-picker"><legend>I’m here to</legend><label className={form.role === 'donor' ? 'selected' : ''}><input type="radio" name="role" value="donor" checked={form.role === 'donor'} onChange={() => setForm({ ...form, role: 'donor' })} /><Heart size={16} /> Give support</label><label className={form.role === 'uploader' ? 'selected' : ''}><input type="radio" name="role" value="uploader" checked={form.role === 'uploader'} onChange={() => setForm({ ...form, role: 'uploader' })} /><Upload size={16} /> Ask for support</label></fieldset>}<button className="button-primary auth-submit" disabled={loading}>{loading ? 'One moment…' : mode === 'login' ? 'Sign in' : 'Create account'}<ArrowRight size={17} /></button></form><div className="auth-switch">{mode === 'login' ? 'New to GENERA?' : 'Already part of GENERA?'} <button onClick={() => setMode(mode === 'login' ? 'register' : 'login')}>{mode === 'login' ? 'Create an account' : 'Sign in'}</button></div><div className="auth-security"><ShieldCheck size={15} /> Your account and personal information stay protected.</div></div></section></main> }
function capitalize(value) { return value.charAt(0).toUpperCase() + value.slice(1) }
function viewLabel(view, role) { return ({ discover: 'Discover bills', 'for-you': 'For you', 'my-bills': role === 'donor' ? 'Payment history' : 'My bills', review: 'Review queue', notifications: 'Notifications' })[view] || 'Overview' }

const root = import.meta.hot?.data.root || createRoot(document.getElementById('root'))
root.render(<App />)
if (import.meta.hot) import.meta.hot.data.root = root