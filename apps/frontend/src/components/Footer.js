"use client";

import React from "react";

export function Footer() {
  return (
    <footer className="relative w-full bg-[#0B1120] text-slate-400 py-16 overflow-hidden border-t border-slate-900">
      {/* Background ambient glow */}
      <div className="absolute inset-0 pointer-events-none opacity-20" style={{
        backgroundImage: "radial-gradient(circle at 50% 100%, #1e3a8a 0%, transparent 60%)"
      }} />

      <div className="relative w-full max-w-7xl mx-auto px-6 z-10">
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-10 lg:gap-12 mb-12">
          
          {/* Brand Column */}
          <div className="lg:col-span-2 space-y-5">
            <div className="flex items-center gap-2">
              <img
                src="/logo.png"
                alt="Orbit Logo"
                className="h-14 w-auto object-contain brightness-0 invert"
              />
            </div>
            <p className="text-sm text-slate-400 leading-relaxed max-w-sm">
              Connect dashboards, projects, and reports across every device in one continuous workspace. Find high-probability trades with edge, not hope.
            </p>
          </div>

          {/* Product and Resources columns side-by-side on mobile */}
          <div className="grid grid-cols-2 gap-8 lg:col-span-2">
            {/* Column 2: Product */}
            <div>
              <h4 className="text-white text-xs font-black uppercase tracking-widest mb-4">Product</h4>
              <ul className="space-y-3 text-sm">
                <li><a href="#" className="hover:text-white transition-colors">Features</a></li>
                <li><a href="#" className="hover:text-white transition-colors">Pricing</a></li>
                <li><a href="#" className="hover:text-white transition-colors">Integrations</a></li>
                <li><a href="#" className="hover:text-white transition-colors">Changelog</a></li>
              </ul>
            </div>

            {/* Column 3: Resources */}
            <div>
              <h4 className="text-white text-xs font-black uppercase tracking-widest mb-4">Resources</h4>
              <ul className="space-y-3 text-sm">
                <li><a href="#" className="hover:text-white transition-colors">Documentation</a></li>
                <li><a href="#" className="hover:text-white transition-colors">Help Center</a></li>
                <li><a href="#" className="hover:text-white transition-colors">Guides & Tutorials</a></li>
                <li><a href="#" className="hover:text-white transition-colors">API Status</a></li>
              </ul>
            </div>
          </div>

          {/* Column 4: Newsletter / Stay Updated */}
          <div>
            <h4 className="text-white text-xs font-black uppercase tracking-widest mb-4">Stay Updated</h4>
            <p className="text-xs text-slate-400 leading-relaxed mb-4">
              Subscribe to our newsletter for release notes and trading insights.
            </p>
            <form className="space-y-2.5" onSubmit={(e) => e.preventDefault()}>
              <input
                type="email"
                required
                placeholder="Enter your email"
                className="w-full h-11 px-4 text-xs text-white placeholder-slate-500 bg-[#0e1627] border border-slate-800 rounded-full focus:outline-none focus:border-sky-500/60 focus:ring-1 focus:ring-sky-500/20 font-semibold"
              />
              <button
                type="submit"
                className="w-full h-11 bg-white hover:bg-slate-200 text-slate-950 text-xs font-black uppercase tracking-wider rounded-full transition-all cursor-pointer shadow-md duration-200 active:scale-95"
              >
                Subscribe
              </button>
            </form>
          </div>

        </div>

        {/* Divider */}
        <div className="w-full h-[1px] bg-slate-900 mb-8" />

        {/* Bottom Row */}
        <div className="flex flex-col sm:flex-row items-center justify-between gap-4">
          <span className="text-xs text-slate-500">
            &copy; {new Date().getFullYear()} Orbit Inc. All rights reserved.
          </span>

          {/* Social Links */}
          <div className="flex items-center gap-6">
            {/* Facebook */}
            <a href="#" aria-label="Facebook" className="text-slate-500 hover:text-white transition-colors duration-150">
              <svg className="w-5 h-5 fill-current" viewBox="0 0 24 24">
                <path d="M22 12c0-5.52-4.48-10-10-10S2 6.48 2 12c0 4.84 3.44 8.87 8 9.8V15H8v-3h2V9.5C10 7.57 11.57 6 13.5 6H16v3h-2c-.55 0-1 .45-1 1v2h3v3h-3v6.95c4.56-.93 8-4.96 8-9.75z" />
              </svg>
            </a>
            
            {/* Instagram */}
            <a href="#" aria-label="Instagram" className="text-slate-500 hover:text-white transition-colors duration-150">
              <svg className="w-5 h-5 fill-current" viewBox="0 0 24 24">
                <path d="M12 2.163c3.204 0 3.584.012 4.85.07 3.252.148 4.771 1.691 4.919 4.919.058 1.265.069 1.645.069 4.849 0 3.205-.012 3.584-.069 4.849-.149 3.225-1.664 4.771-4.919 4.919-1.266.058-1.644.07-4.85.07-3.204 0-3.584-.012-4.849-.07-3.26-.149-4.771-1.699-4.919-4.92-.058-1.265-.07-1.644-.07-4.849 0-3.204.013-3.583.07-4.849.149-3.227 1.664-4.771 4.919-4.919 1.266-.057 1.645-.069 4.849-.069zM12 0C8.741 0 8.333.014 7.053.072 2.695.272.273 2.69.073 7.051.014 8.333 0 8.741 0 12c0 3.259.014 3.668.072 4.948.2 4.358 2.618 6.78 6.98 6.98 1.281.058 1.689.072 4.948.072 3.259 0 3.668-.014 4.948-.072 4.354-.2 6.782-2.618 6.979-6.98.059-1.28.073-1.689.073-4.948 0-3.259-.014-3.667-.072-4.947-.196-4.354-2.617-6.78-6.979-6.98C15.668.014 15.259 0 12 0zm0 5.838a6.162 6.162 0 100 12.324 6.162 6.162 0 000-12.324zM12 16a4 4 0 110-8 4 4 0 010 8zm6.406-11.845a1.44 1.44 0 100 2.881 1.44 1.44 0 000-2.881z" />
              </svg>
            </a>
            
            {/* Snapchat */}
            <a href="#" aria-label="Snapchat" className="text-slate-500 hover:text-white transition-colors duration-150">
              <svg className="w-5 h-5 fill-current" viewBox="0 0 24 24">
                <path d="M12.03 2c-3.15 0-5.75 1.58-5.8 4.67 0 1.25.75 2.12 1.25 2.62a1.37 1.37 0 01.38.88c0 .28-.15.42-.42.6a3.83 3.83 0 00-1.87 2.37 2 2 0 00.35 1.75c.37.5.95.75 1.8.75a6.52 6.52 0 001.37-.18c.32-.08.5-.02.63.15.53.67 1.25 1.38 2.3 1.38 1.03 0 1.75-.7 2.28-1.37a.8.8 0 01.63-.16 6.52 6.52 0 001.37.17c.85 0 1.43-.25 1.8-.75a2 2 0 00.35-1.75 3.83 3.83 0 00-1.87-2.37c-.27-.18-.42-.32-.42-.6a1.37 1.37 0 01.38-.88c.5-.5 1.25-1.37 1.25-2.62C17.78 3.58 15.18 2 12.03 2z" />
              </svg>
            </a>
            
            {/* TikTok */}
            <a href="#" aria-label="TikTok" className="text-slate-500 hover:text-white transition-colors duration-150">
              <svg className="w-5 h-5 fill-current" viewBox="0 0 24 24">
                <path d="M12.525.02c1.31 0 2.58.33 3.7.96v4.61a5.61 5.61 0 01-3.16-.96v8.44c0 3.06-2.48 5.54-5.54 5.54S2 16.13 2 13.07s2.48-5.54 5.54-5.54c.48 0 .94.06 1.38.18v4.46c-.4-.14-.82-.2-1.38-.2-1.93 0-3.5 1.57-3.5 3.5s1.57 3.5 3.5 3.5 3.5-1.57 3.5-3.5V0h3.485z" />
              </svg>
            </a>
            
            {/* Twitter */}
            <a href="#" aria-label="Twitter" className="text-slate-500 hover:text-white transition-colors duration-150">
              <svg className="w-5 h-5 fill-current" viewBox="0 0 24 24">
                <path d="M23.953 4.57a10 10 0 01-2.825.775 4.958 4.958 0 002.163-2.723c-.951.555-2.005.959-3.127 1.184a4.92 4.92 0 00-8.384 4.482C7.69 8.095 4.067 6.13 1.64 3.162a4.822 4.822 0 00-.666 2.475c0 1.71.87 3.213 2.188 4.096a4.904 4.904 0 01-2.228-.616v.06a4.923 4.923 0 003.946 4.827 4.996 4.996 0 01-2.212.085 4.936 4.936 0 004.604 3.417 9.867 9.867 0 01-6.102 2.105c-.39 0-.779-.023-1.17-.067a13.995 13.995 0 007.557 2.209c9.053 0 13.998-7.496 13.998-13.985 0-.21 0-.42-.015-.63A9.935 9.935 0 0024 4.59z" />
              </svg>
            </a>
          </div>
        </div>

      </div>
    </footer>
  );
}
