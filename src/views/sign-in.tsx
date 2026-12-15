import { useEffect, useState } from 'react'
import { useApp, type Result } from '@/state'
import { api } from '@/lib/api'
import { ROLE_LABEL } from '@/data/permissions'
import { ResultAlert } from '@/components/result-alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Field, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'

export function SignInView() {
  const { db, signIn } = useApp()
  const [mode, setMode] = useState<'loading' | 'demo' | 'private' | 'offline'>('loading')
  const [result, setResult] = useState<Result | null>(null)
  const [pending, setPending] = useState(false)
  const [retry, setRetry] = useState(0)
  const manager = db.users.find((u) => u.id === 'u-dm')!
  useEffect(() => {
    const controller = new AbortController()
    api<{ demo: boolean }>('/api/auth/mode', { signal: controller.signal })
      .then(({ demo }) => { if (!controller.signal.aborted) setMode(demo ? 'demo' : 'private') })
      .catch(() => { if (!controller.signal.aborted) setMode('offline') })
    return () => controller.abort()
  }, [retry])

  async function enter(email: string, password = '') {
    setPending(true)
    const r = await signIn(email, password)
    if (!r.ok) {
      setResult(r)
      setPending(false)
    }
  }

  return (
    <div className="grid min-h-screen place-items-center bg-muted p-5">
      <Card className="w-full max-w-md">
        <CardHeader>
          <div className="mb-3 grid size-11 place-items-center rounded-lg bg-primary font-bold text-primary-foreground">PW</div>
          <CardTitle className="text-2xl">Pita Way</CardTitle>
          <CardDescription>Hourly demand and staffing • Clarkston, MI</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4">
          {mode === 'loading' && <p role="status">Connecting to the API…</p>}
          {mode === 'offline' && <>
            <p role="alert">API unavailable. Start the backend on 127.0.0.1 port 8000.</p>
            <Button onClick={() => { setMode('loading'); setRetry((r) => r + 1) }}>Retry connection</Button>
          </>}
          {mode === 'demo' && <>
            <div className="rounded-lg border bg-muted/60 p-3 text-sm">
              <strong>Class demo · Synthetic data</strong>
              <p className="mt-1 text-muted-foreground">Explore two forecast weeks and see how hourly sales translate to crew coverage. No password required.</p>
            </div>
            <Button size="lg" disabled={pending} onClick={() => enter(manager.signInReference)}>Open Clarkston demo</Button>
            <details>
              <summary className="cursor-pointer text-sm text-muted-foreground">Other demo roles</summary>
              <div className="mt-2 grid gap-1">
                {db.users.filter((u) => u.id !== manager.id).map((u) => (
                  <Button key={u.id} variant="ghost" className="h-auto justify-start text-left text-xs whitespace-normal" disabled={pending || !u.active}
                    onClick={() => enter(u.signInReference)}>{ROLE_LABEL[u.role]} · {u.name}{u.active ? '' : ' (inactive)'}</Button>
                ))}
              </div>
            </details>
          </>}
          {mode === 'private' && <form onSubmit={(e) => {
            e.preventDefault()
            const form = new FormData(e.currentTarget)
            enter(String(form.get('email')), String(form.get('password')))
          }}>
            <FieldGroup>
              <Field>
                <FieldLabel htmlFor="email">Manager email</FieldLabel>
                <Input id="email" name="email" type="email" autoComplete="username" required />
              </Field>
              <Field>
                <FieldLabel htmlFor="password">Password</FieldLabel>
                <Input id="password" name="password" type="password" autoComplete="current-password" required />
              </Field>
              <Button type="submit" disabled={pending}>Sign in</Button>
            </FieldGroup>
          </form>}
          <ResultAlert result={result} />
        </CardContent>
      </Card>
    </div>
  )
}
