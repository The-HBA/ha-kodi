// A fake Home Assistant `hass` object for the browser tests.
// Websocket commands (docs/contracts.md, C1) answer from `handlers`; tests read `calls`.
export function createFakeHass({ handlers = {}, states = {}, entities = {}, user = { is_admin: false } } = {}) {
  const calls = [];
  const subscribers = new Map();
  const hass = {
    states,
    entities,
    user,
    language: "en",
    config: { time_zone: "Asia/Riyadh" },
    themes: { darkMode: false },
    calls,
    unsubscribed: 0,
    async callWS(msg) {
      calls.push(msg);
      const handler = handlers[msg.type];
      if (!handler) throw { code: "unknown_command", message: `No fake for ${msg.type}` };
      return handler(msg);
    },
    async callService(domain, service, data) {
      calls.push({ type: "call_service", domain, service, data });
    },
    connection: {
      async subscribeMessage(callback, msg) {
        calls.push(msg);
        subscribers.set(msg.type, callback);
        return () => {
          subscribers.delete(msg.type);
          hass.unsubscribed += 1;
        };
      },
    },
    // Test helper: push one event to the subscriber of a command type.
    push(type, event) {
      subscribers.get(type)?.(event);
    },
  };
  return hass;
}
