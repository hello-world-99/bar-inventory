import { Component, type ErrorInfo, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { reportError } from "../lib/errorReport";

interface Props {
  children: ReactNode;
  /** A new key (e.g. the page path) clears the error: another page may work. */
  resetKey?: string;
}

interface State {
  error: Error | null;
  key?: string;
}

/**
 * Without it a render error unmounts the whole app: a white page (agent-room, reply 385). With it the error is
 * reported to the backend log and the page says so, with "Try again" and "Reload".
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, key: this.props.resetKey };

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error };
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    return props.resetKey !== state.key ? { error: null, key: props.resetKey } : null;
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    reportError("render", error, info.componentStack ?? "");
  }

  reset = (): void => this.setState({ error: null });

  render() {
    return this.state.error ? <Fallback onRetry={this.reset} /> : this.props.children;
  }
}

function Fallback({ onRetry }: { onRetry: () => void }) {
  const { t } = useTranslation();
  return (
    <div role="alert" className="mx-auto mt-16 max-w-md rounded-xl border border-zinc-200 bg-white p-6 text-center shadow-sm">
      <h1 className="text-lg font-semibold text-zinc-900">{t("crash.title")}</h1>
      <p className="mt-2 text-sm text-zinc-600">{t("crash.text")}</p>
      <div className="mt-5 flex flex-wrap justify-center gap-2">
        <button type="button" onClick={onRetry} className="rounded-lg border border-zinc-300 px-4 py-2 text-sm hover:bg-zinc-50">
          {t("crash.retry")}
        </button>
        <button
          type="button"
          onClick={() => window.location.reload()}
          className="rounded-lg bg-zinc-900 px-4 py-2 text-sm text-white hover:bg-zinc-700"
        >
          {t("crash.reload")}
        </button>
        <a href="/" className="rounded-lg px-4 py-2 text-sm text-zinc-600 underline hover:text-zinc-900">
          {t("crash.home")}
        </a>
      </div>
    </div>
  );
}
