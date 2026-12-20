import { execFileSync } from "node:child_process"

export default {
  id: "agent-memory",
  async setup(ctx) {
    await ctx.session.hook("context", event => {
      try {
        const [cmd, ...args] = __ARGV__
        const text = execFileSync(cmd, args, {
          encoding: "utf8", timeout: __TIMEOUT__, stdio: ["ignore", "pipe", "ignore"]
        })
        const last = event.system.at(-1)
        if (text && typeof last?.text === "string") {
          event.system[event.system.length - 1] = { ...last, text: last.text + "\n" + text }
        }
      } catch { /* A memory failure must not block the request. */ }
    })
  }
}
