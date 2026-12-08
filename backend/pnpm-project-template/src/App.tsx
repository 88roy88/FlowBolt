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
            <path d="M4.13 5.5H19.87L20.64 8.37H3.36Z" fill="#a8e4e0" stroke="#a8e4e0" />
            <path d="M2.77 10.57H21.23L21.99 13.43H2.01Z" fill="#2bbcc4" stroke="#2bbcc4" />
            <path d="M1.42 15.63H22.58L23.35 18.5H0.65Z" fill="#1aa6c8" stroke="#1aa6c8" />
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
