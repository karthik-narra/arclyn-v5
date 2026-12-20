import { api } from './client.js'
import { parseHealth } from './contracts.js'

// Only provider facts are shared. Index state belongs to a particular revision.
export class Health extends EventTarget {
  /** @type {import('./contracts.js').Capabilities|undefined} */
  last
  checking = false
  error = ''
  time = 0
  version = 0
  failedAt = 0
  queued = false
  ollama = false
  // Coalesce rebuild notifications while another probe is settling.
  afterChange() {
    if (this.checking) {
      this.queued = true
      return
    }
    return this.refresh(true)
  }
  /** @param {boolean} [force] @param {()=>Promise<unknown>} [probe] */
  async refresh(
    force = false,
    probe = () =>
      api(this.ollama ? 'runtime?ollama=true' : 'runtime', { signal: AbortSignal.timeout(5500) }),
  ) {
    if (!force && (this.checking || (!this.error && Date.now() - this.time < 4000))) return
    const id = ++this.version
    this.checking = true
    this.dispatchEvent(new Event('change'))
    try {
      const result = parseHealth(await probe())
      if (id !== this.version) return
      this.error = ''
      this.failedAt = 0
      this.last = result
      this.time = Date.now()
    } catch (err) {
      if (id === this.version) {
        this.failedAt = Date.now()
        this.error =
          err instanceof Error && err.message.startsWith('404')
            ? 'This server predates the desktop launcher. Run Start-Arclyn.bat and use the URL it prints.'
            : 'Probe failed · ' + (err instanceof Error ? err.message : 'Retry')
      }
    } finally {
      if (id === this.version) {
        this.checking = false
        if (this.queued) {
          this.queued = false
          void this.refresh(true, probe)
        } else this.dispatchEvent(new Event('change'))
      }
    }
  }
  /** @param {string|undefined} state */
  label(state) {
    const prefix = this.checking && !state ? 'Checking…' : this.error ? 'Probe failed' : ''
    return prefix ? prefix + (state ? ' · last ' + state : '') : state || 'Not checked'
  }
  /** @param {AbortSignal} signal */
  watch(signal) {
    const tick = () => {
      if (document.hidden || this.checking || signal.aborted || Date.now() - this.failedAt < 4000) return
      const changing =
        this.last?.managed &&
        [this.last.bge, ...Object.values(this.last.models).map((v) => v.state)].some(
          (s) => s === 'starting' || s === 'recovering' || s === 'busy',
        )
      void this.refresh(Boolean(changing))
    }
    const timer = setInterval(tick, 1000)
    signal.addEventListener('abort', () => clearInterval(timer), { once: true })
    document.addEventListener('visibilitychange', tick, { signal })
    window.addEventListener('online', tick, { signal })
    tick()
  }
  /** @param {string} alias */
  async select(alias) {
    if (!['small', 'coder', 'bge'].includes(alias) || !this.last?.managed) return
    const res = await fetch('/ai/runtime/' + alias, {
      method: 'POST',
      headers: { 'X-Arclyn-Intent': 'select' },
      signal: AbortSignal.timeout(5500),
    })
    if (!res.ok)
      throw Error(
        'Local startup request failed (' + res.status + '). Check the launcher console and retry.',
      )
    await this.afterChange()
  }
  get checked() {
    return this.time
      ? 'Last check ' + new Date(this.time).toLocaleTimeString()
      : 'No successful check yet'
  }
}
export const health = new Health()
