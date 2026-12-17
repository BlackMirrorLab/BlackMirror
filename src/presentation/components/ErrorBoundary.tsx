import { Component, ErrorInfo, ReactNode } from 'react';

interface ErrorBoundaryProps {
    title?: string;
    children: ReactNode;
}

interface ErrorBoundaryState {
    error: Error | null;
}

/**
 * Catches render errors inside a section of the app and shows a retry card
 * instead of letting the whole SPA white-screen. Remounting the boundary
 * (e.g. by changing its key on navigation) clears the error state.
 */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
    state: ErrorBoundaryState = { error: null };

    static getDerivedStateFromError(error: Error): ErrorBoundaryState {
        return { error };
    }

    componentDidCatch(error: Error, info: ErrorInfo) {
        console.error('[BlackMirror] Render error:', error, info.componentStack);
    }

    private handleRetry = () => this.setState({ error: null });

    render() {
        const { error } = this.state;
        if (error) {
            return (
                <div className="flex h-64 flex-col items-center justify-center gap-3 rounded-2xl border border-red-500/20 bg-black/40 text-gray-400">
                    <p className="text-lg font-medium text-red-300">{this.props.title ?? 'Algo salió mal en esta sección'}</p>
                    <p className="max-w-md text-center text-sm break-words">{error.message || 'Error inesperado'}</p>
                    <button
                        onClick={this.handleRetry}
                        className="px-6 py-2 rounded-xl border border-white/10 bg-white/5 text-sm font-semibold text-white transition-colors hover:bg-white/10"
                    >
                        Reintentar
                    </button>
                </div>
            );
        }
        return this.props.children;
    }
}
