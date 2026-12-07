export default function App() {
  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-950 via-slate-900 to-slate-950 flex items-center justify-center">
      <div className="text-center space-y-6">
        <div className="relative">
          <div className="w-16 h-16 mx-auto rounded-2xl bg-gradient-to-br from-violet-500 to-indigo-600 flex items-center justify-center shadow-lg shadow-violet-500/20">
            <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z" />
            </svg>
          </div>
          <div className="absolute inset-0 w-16 h-16 mx-auto rounded-2xl bg-gradient-to-br from-violet-500 to-indigo-600 blur-xl opacity-30 animate-pulse" />
        </div>
        <div className="space-y-2">
          <h1 className="text-2xl font-semibold text-white tracking-tight">
            Ready to build
          </h1>
          <p className="text-slate-400 text-sm max-w-xs mx-auto">
            Describe what you'd like to create and BuildApp will generate it for you
          </p>
        </div>
        <div className="flex items-center justify-center gap-1.5">
          <span className="w-1.5 h-1.5 rounded-full bg-violet-400 animate-bounce [animation-delay:0ms]" />
          <span className="w-1.5 h-1.5 rounded-full bg-violet-400 animate-bounce [animation-delay:150ms]" />
          <span className="w-1.5 h-1.5 rounded-full bg-violet-400 animate-bounce [animation-delay:300ms]" />
        </div>
        <div className="flex items-center justify-center pt-4">
          <svg width="36" height="36" viewBox="0 0 24 24" strokeWidth={1} strokeLinejoin="round">
            <path d="M5.38 4.5H18.62L19.66 8H4.34Z" fill="#a8e4e0" stroke="#a8e4e0" />
            <path d="M3.67 10.25H20.33L21.37 13.75H2.63Z" fill="#5fcdd4" stroke="#5fcdd4" />
            <path d="M1.96 16H22.04L23.08 19.5H0.92Z" fill="#2a9fdb" stroke="#2a9fdb" />
          </svg>
          <span className="text-3xl font-bold tracking-tight">
            <span className="text-[#2bbcc4]">Build</span>
            <span className="text-white">App</span>
          </span>
        </div>
      </div>
    </div>
  );
}
