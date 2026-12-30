import { useState } from 'react'
import { logIn } from './api.js'
import { BUTTON, Failure, INPUT } from './ui.jsx'

export default function Login({ onLogin }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [failure, setFailure] = useState('')
  const [sending, setSending] = useState(false)

  const send = async (event) => {
    event.preventDefault()
    if (!email.trim() || !password) return setFailure('Please enter your email and password.')
    setFailure('')
    setSending(true)
    try {
      onLogin(await logIn(email.trim(), password))
    } catch (error) {
      setPassword('')
      setFailure(error.message)
      setSending(false)
    }
  }

  return (
    <section className="mx-auto max-w-sm">
      <h1 className="text-4xl font-bold">FixFlow</h1>
      <p className="mt-2 text-lg text-slate-600">Log in to report a problem or follow a repair.</p>
      <form onSubmit={send} noValidate className="mt-8 space-y-4">
        <div>
          <label htmlFor="email" className="font-medium">Email</label>
          <input id="email" type="email" autoComplete="username" required className={INPUT} disabled={sending}
            value={email} onChange={(event) => setEmail(event.target.value)} />
        </div>
        <div>
          <label htmlFor="password" className="font-medium">Password</label>
          <input id="password" type="password" autoComplete="current-password" required className={INPUT}
            disabled={sending} value={password} onChange={(event) => setPassword(event.target.value)} />
        </div>
        {failure && <Failure message={failure} />}
        <button type="submit" disabled={sending} className={BUTTON}>{sending ? 'Logging in…' : 'Log in'}</button>
      </form>
    </section>
  )
}
