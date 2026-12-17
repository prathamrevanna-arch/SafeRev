import React from "react";
import { createRoot } from "react-dom/client";
import App, { ReviewBoundary } from "./App";
import "./styles.css";
import StudyDemo from "./StudyDemo";

class AppErrorBoundary extends React.Component<
  React.PropsWithChildren,
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error("SafeRev page rendering failed", error, info.componentStack);
  }

  render() {
    return this.state.failed ? <ReviewBoundary /> : this.props.children;
  }
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AppErrorBoundary>
      {new URLSearchParams(location.search).get("demo") === "routes" ? (
        <StudyDemo />
      ) : (
        <App />
      )}
    </AppErrorBoundary>
  </React.StrictMode>,
);
