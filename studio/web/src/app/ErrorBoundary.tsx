import { Component, type PropsWithChildren } from "react";
export class ErrorBoundary extends Component<PropsWithChildren> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <main role="alert">
        <h1>Không thể hiển thị trang</h1>
        <button onClick={() => location.reload()}>Tải lại</button>
      </main>
    ) : (
      this.props.children
    );
  }
}
