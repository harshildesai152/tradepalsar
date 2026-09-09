"use client";

import React, { useState } from "react";

export function QuoteSection() {
  const [formData, setFormData] = useState({
    firstName: "",
    lastName: "",
    email: "",
    countryCode: "+971",
    contactNumber: "",
    message: ""
  });

  const [status, setStatus] = useState({
    submitting: false,
    success: false,
    error: ""
  });

  const handleChange = (e) => {
    const { name, value } = e.target;
    setFormData(prev => ({
      ...prev,
      [name]: value
    }));
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    setStatus({ submitting: true, success: false, error: "" });

    // Simulate API request
    setTimeout(() => {
      setStatus({
        submitting: false,
        success: true,
        error: ""
      });
      setFormData({
        firstName: "",
        lastName: "",
        email: "",
        countryCode: "+971",
        contactNumber: "",
        message: ""
      });

      // Clear success notification after 5 seconds
      setTimeout(() => {
        setStatus(prev => ({ ...prev, success: false }));
      }, 5000);
    }, 1200);
  };

  return (
    <section className="relative w-full py-16 md:py-24 overflow-hidden bg-white border-t border-slate-100">
      {/* Light Blue glow background from Image 1 */}
      <div className="absolute inset-0 pointer-events-none opacity-45" style={{
        backgroundImage: "radial-gradient(circle at 50% 40%, #e0f2fe 0%, #f0f9ff 50%, #ffffff 100%)",
      }} />

      {/* Dotted Grid Background from Image 1 */}
      <div className="absolute inset-0 pointer-events-none opacity-15" style={{
        backgroundImage: `
          linear-gradient(to right, #0284c7 1px, transparent 1px),
          linear-gradient(to bottom, #0284c7 1px, transparent 1px)
        `,
        backgroundSize: "48px 48px",
      }} />

      {/* Decorative side accent lines */}
      <div className="absolute left-0 top-1/4 w-32 h-[1px] bg-gradient-to-r from-blue-300/30 to-transparent pointer-events-none" />
      <div className="absolute right-0 top-2/3 w-32 h-[1px] bg-gradient-to-l from-blue-300/30 to-transparent pointer-events-none" />

      <div className="relative w-full max-w-7xl mx-auto px-4 z-10">

        {/* Layout Wrapper */}
        <div className="flex flex-col lg:flex-row items-center justify-between gap-8 lg:gap-12 max-w-7xl mx-auto">

          {/* Form Card */}
          <div className="bg-white rounded-[2.5rem] border border-slate-100 shadow-xl p-6 md:p-10 w-full lg:max-w-[780px] flex flex-col justify-between">
            <div>
              {/* Heading */}
              <h2 className="text-3xl md:text-4xl font-black text-[#0f243e] tracking-tight mb-3">
                Send us a message
              </h2>

              {/* Subtitle */}
              <p className="text-slate-500 font-medium text-xs md:text-sm leading-relaxed mb-10 max-w-2xl">
                Do you have a question? A complaint? Or need any help to choose the right product from Zalomi. Feel free to contact us
              </p>

              {/* Form Element */}
              <form onSubmit={handleSubmit} className="space-y-6">

                {/* Row 1: First Name & Last Name */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                  <div>
                    <label htmlFor="firstName" className="block text-slate-800 text-xs font-black mb-2 ml-1">
                      First Name
                    </label>
                    <input
                      type="text"
                      id="firstName"
                      name="firstName"
                      required
                      placeholder="Enter your first name"
                      value={formData.firstName}
                      onChange={handleChange}
                      className="w-full h-[52px] px-6 text-sm text-slate-800 placeholder-slate-400 bg-white border border-slate-200 rounded-full focus:outline-none focus:border-[#0f243e] focus:ring-2 focus:ring-slate-100 transition-all font-semibold"
                    />
                  </div>

                  <div>
                    <label htmlFor="lastName" className="block text-slate-800 text-xs font-black mb-2 ml-1">
                      Last Name
                    </label>
                    <input
                      type="text"
                      id="lastName"
                      name="lastName"
                      required
                      placeholder="Enter your Last name"
                      value={formData.lastName}
                      onChange={handleChange}
                      className="w-full h-[52px] px-6 text-sm text-slate-800 placeholder-slate-400 bg-white border border-slate-200 rounded-full focus:outline-none focus:border-[#0f243e] focus:ring-2 focus:ring-slate-100 transition-all font-semibold"
                    />
                  </div>
                </div>

                {/* Row 2: Email & Contact Details */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                  <div>
                    <label htmlFor="email" className="block text-slate-800 text-xs font-black mb-2 ml-1">
                      Email
                    </label>
                    <input
                      type="email"
                      id="email"
                      name="email"
                      required
                      placeholder="Enter your email"
                      value={formData.email}
                      onChange={handleChange}
                      className="w-full h-[52px] px-6 text-sm text-slate-800 placeholder-slate-400 bg-white border border-slate-200 rounded-full focus:outline-none focus:border-[#0f243e] focus:ring-2 focus:ring-slate-100 transition-all font-semibold"
                    />
                  </div>

                  <div>
                    <label htmlFor="contactNumber" className="block text-slate-800 text-xs font-black mb-2 ml-1">
                      Contact Details
                    </label>

                    {/* Integrated Country Dropdown + Number Field */}
                    <div className="flex items-center w-full bg-white border border-slate-200 rounded-full focus-within:border-[#0f243e] focus-within:ring-2 focus-within:ring-slate-100 transition-all overflow-hidden h-[52px]">

                      {/* Custom dropdown */}
                      <div className="relative flex items-center h-full px-4 border-r border-slate-150 bg-slate-50/50 shrink-0">
                        <select
                          id="countryCode"
                          name="countryCode"
                          value={formData.countryCode}
                          onChange={handleChange}
                          className="appearance-none bg-transparent pr-6 text-xs md:text-sm font-black text-slate-800 focus:outline-none cursor-pointer"
                        >
                          <option value="+971">+971</option>
                          <option value="+91">+91</option>
                          <option value="+1">+1</option>
                          <option value="+44">+44</option>
                        </select>
                        <div className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2">
                          <svg className="w-3.5 h-3.5 text-slate-600" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                            <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 8.25l-7.5 7.5-7.5-7.5" />
                          </svg>
                        </div>
                      </div>

                      <input
                        type="tel"
                        id="contactNumber"
                        name="contactNumber"
                        required
                        placeholder="Enter your contact number"
                        value={formData.contactNumber}
                        onChange={handleChange}
                        className="flex-1 px-5 h-full text-sm text-slate-800 placeholder-slate-400 focus:outline-none bg-transparent font-semibold"
                      />
                    </div>
                  </div>
                </div>

                {/* Row 3: Message */}
                <div>
                  <label htmlFor="message" className="block text-slate-800 text-xs font-black mb-2 ml-1">
                    Message
                  </label>
                  <textarea
                    id="message"
                    name="message"
                    required
                    rows="4"
                    placeholder="Enter your message"
                    value={formData.message}
                    onChange={handleChange}
                    className="w-full px-6 py-4 text-sm text-slate-800 placeholder-slate-400 bg-white border border-slate-200 rounded-[1.5rem] focus:outline-none focus:border-[#0f243e] focus:ring-2 focus:ring-slate-100 transition-all font-semibold resize-none min-h-[140px]"
                  />
                </div>

                {/* Success & Pending messages */}
                {status.success && (
                  <div className="bg-emerald-50 border border-emerald-100 text-emerald-800 text-xs font-bold px-4 py-3 rounded-xl flex items-center gap-2">
                    <svg className="w-4 h-4 text-emerald-600 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M4.5 12.75l6 6 9-13.5" />
                    </svg>
                    <span>Thank you! Your message has been sent successfully.</span>
                  </div>
                )}

                {/* Submit button Container */}
                <div className="flex justify-end pt-2">
                  <button
                    type="submit"
                    disabled={status.submitting}
                    className="bg-[#0e2238] hover:bg-[#183655] text-white text-xs font-black uppercase tracking-wider py-4 px-9 rounded-full transition-all cursor-pointer shadow-md active:scale-95 duration-200 flex items-center justify-center gap-2 disabled:opacity-70 disabled:cursor-not-allowed"
                  >
                    {status.submitting ? (
                      <>
                        <svg className="animate-spin -ml-1 mr-2 h-4 w-4 text-white" fill="none" viewBox="0 0 24 24">
                          <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                          <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                        </svg>
                        Sending...
                      </>
                    ) : (
                      "Send a Message"
                    )}
                  </button>
                </div>

              </form>
            </div>
          </div>

          {/* Right Panel: iPhone Mockup Showcase (Outside the card) */}
          <div className="flex flex-col justify-center items-center relative min-h-[400px] lg:min-h-[550px] w-full lg:max-w-[480px]">
            {/* Premium iPhone Mockup Display Container */}
            <div className="relative z-10 w-full max-w-[280px] md:max-w-[320px] lg:max-w-[350px] mx-auto transition-all duration-500 ease-out hover:scale-[1.03] hover:-translate-y-2 cursor-pointer">
              {/* iPhone Frame Image */}
              <img
                src="/iphone_mockup.png"
                alt="Orbit iPhone Mockup"
                className="w-full h-auto drop-shadow-[0_25px_50px_rgba(15,36,62,0.18)] select-none"
              />

              {/* iPhone Screen Content Overlay (Strictly positioned inside bounds) */}
              <div className="absolute top-[3.5%] bottom-[4%] left-[6.5%] right-[6.5%] flex flex-col justify-between p-4 md:p-6 text-slate-900 overflow-hidden select-none" style={{ fontFamily: "var(--font-sans)" }}>
                
                {/* 1. Status Bar */}
                <div className="flex justify-between items-center text-[10px] md:text-xs font-semibold px-1.5 opacity-90">
                  <span>9:41</span>
                  <div className="flex items-center gap-2">
                    {/* Signal strength SVG */}
                    <svg className="w-3.5 h-3.5 fill-current" viewBox="0 0 24 24">
                      <path d="M2 22h20V2z" />
                    </svg>
                    {/* Wifi SVG */}
                    <svg className="w-3.5 h-3.5 fill-current" viewBox="0 0 24 24">
                      <path d="M12 21l-12-12a17 17 0 0 1 24 0z" />
                    </svg>
                    {/* Battery SVG */}
                    <svg className="w-4 h-4 fill-current" viewBox="0 0 24 24">
                      <path d="M17 5H3a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2zM21 9h2v6h-2z" />
                    </svg>
                  </div>
                </div>

                {/* 2. Brand & Header */}
                <div className="mt-2 text-center">
                  <span className="text-[9px] md:text-[10px] font-black uppercase tracking-widest text-sky-600 block mb-1">
                    Zalomi
                  </span>
                  <h3 className="text-xs md:text-sm lg:text-base font-black leading-tight tracking-tight text-slate-900">
                    Hi! We are here to help.
                  </h3>
                </div>

                {/* 3. Contact Info (No background inside mockup, per request) */}
                <div className="space-y-4 md:space-y-5 my-auto">
                  {/* Hotline */}
                  <div className="flex items-center gap-3.5 px-1.5">
                    <div className="w-9 h-9 shrink-0 rounded-full border border-slate-900/25 flex items-center justify-center bg-transparent">
                      <svg className="w-[18px] h-[18px] text-slate-900" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M3 12c0-4.97 4.03-9 9-9s9 4.03 9 9" />
                        <rect x="2.5" y="10" width="2" height="5" rx="1" fill="currentColor" />
                        <rect x="19.5" y="10" width="2" height="5" rx="1" fill="currentColor" />
                        <path strokeLinecap="round" strokeLinejoin="round" d="M4 14.5c0 2.5 2 3.5 5 3.5" />
                      </svg>
                    </div>
                    <div className="min-w-0">
                      <span className="text-[9px] md:text-[10px] font-semibold text-slate-600 block mb-0.5">Hotline</span>
                      <a href="tel:+971564983456" className="text-xs md:text-sm font-black text-slate-900 hover:text-sky-600 transition-colors block truncate">
                        +971 56 498 3456
                      </a>
                    </div>
                  </div>

                  {/* SMS / Whatsapp */}
                  <div className="flex items-center gap-3.5 px-1.5">
                    <div className="w-9 h-9 shrink-0 rounded-full border border-slate-900/25 flex items-center justify-center bg-transparent">
                      <svg className="w-[18px] h-[18px] text-slate-900" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M8.625 12a.375.375 0 11-.75 0 .375.375 0 01.75 0zm0 0H8.25m4.125 0a.375.375 0 11-.75 0 .375.375 0 01.75 0zm0 0H12m4.125 0a.375.375 0 11-.75 0 .375.375 0 01.75 0zm0 0h-.375M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" />
                      </svg>
                    </div>
                    <div className="min-w-0">
                      <span className="text-[9px] md:text-[10px] font-semibold text-slate-600 block mb-0.5">WhatsApp</span>
                      <a href="https://wa.me/971553436433" target="_blank" rel="noopener noreferrer" className="text-xs md:text-sm font-black text-slate-900 hover:text-sky-600 transition-colors block truncate">
                        +971 55 343 6433
                      </a>
                    </div>
                  </div>

                  {/* Email */}
                  <div className="flex items-center gap-3.5 px-1.5">
                    <div className="w-9 h-9 shrink-0 rounded-full border border-slate-900/25 flex items-center justify-center bg-transparent">
                      <svg className="w-[18px] h-[18px] text-slate-900" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M21.75 6.75v10.5a2.25 2.25 0 01-2.25 2.25h-15a2.25 2.25 0 01-2.25-2.25V6.75m19.5 0A2.25 2.25 0 0019.5 4.5h-15a2.25 2.25 0 00-2.25 2.25m19.5 0v.243a2.25 2.25 0 01-1.07 1.916l-7.5 4.615a2.25 2.25 0 01-2.36 0L3.32 8.91a2.25 2.25 0 01-1.07-1.916V6.75" />
                      </svg>
                    </div>
                    <div className="min-w-0">
                      <span className="text-[9px] md:text-[10px] font-semibold text-slate-600 block mb-0.5">Email</span>
                      <a href="mailto:support@zalomi.com" className="text-xs md:text-sm font-black text-slate-900 hover:text-sky-600 transition-colors block truncate">
                        support@zalomi.com
                      </a>
                    </div>
                  </div>
                </div>

                {/* 4. Social Media Add */}
                <div className="mt-auto pt-3.5 border-t border-slate-900/10 text-center">
                  <span className="text-[9px] md:text-[10px] lg:text-[11px] font-black uppercase tracking-widest text-slate-500 block mb-3">
                    Connect With Us
                  </span>
                  
                  <div className="flex items-center justify-center gap-4 lg:gap-5">
                    {/* Facebook */}
                    <a href="#" aria-label="Facebook" className="text-slate-900 hover:text-sky-600 transition-transform hover:scale-110 active:scale-95 duration-150">
                      <svg className="w-5 h-5 fill-current" viewBox="0 0 24 24">
                        <path d="M22 12c0-5.52-4.48-10-10-10S2 6.48 2 12c0 4.84 3.44 8.87 8 9.8V15H8v-3h2V9.5C10 7.57 11.57 6 13.5 6H16v3h-2c-.55 0-1 .45-1 1v2h3v3h-3v6.95c4.56-.93 8-4.96 8-9.75z" />
                      </svg>
                    </a>
                    
                    {/* Instagram */}
                    <a href="#" aria-label="Instagram" className="text-slate-900 hover:text-sky-600 transition-transform hover:scale-110 active:scale-95 duration-150">
                      <svg className="w-5 h-5 fill-current" viewBox="0 0 24 24">
                        <path d="M12 2.163c3.204 0 3.584.012 4.85.07 3.252.148 4.771 1.691 4.919 4.919.058 1.265.069 1.645.069 4.849 0 3.205-.012 3.584-.069 4.849-.149 3.225-1.664 4.771-4.919 4.919-1.266.058-1.644.07-4.85.07-3.204 0-3.584-.012-4.849-.07-3.26-.149-4.771-1.699-4.919-4.92-.058-1.265-.07-1.644-.07-4.849 0-3.204.013-3.583.07-4.849.149-3.227 1.664-4.771 4.919-4.919 1.266-.057 1.645-.069 4.849-.069zM12 0C8.741 0 8.333.014 7.053.072 2.695.272.273 2.69.073 7.051.014 8.333 0 8.741 0 12c0 3.259.014 3.668.072 4.948.2 4.358 2.618 6.78 6.98 6.98 1.281.058 1.689.072 4.948.072 3.259 0 3.668-.014 4.948-.072 4.354-.2 6.782-2.618 6.979-6.98.059-1.28.073-1.689.073-4.948 0-3.259-.014-3.667-.072-4.947-.196-4.354-2.617-6.78-6.979-6.98C15.668.014 15.259 0 12 0zm0 5.838a6.162 6.162 0 100 12.324 6.162 6.162 0 000-12.324zM12 16a4 4 0 110-8 4 4 0 010 8zm6.406-11.845a1.44 1.44 0 100 2.881 1.44 1.44 0 000-2.881z" />
                      </svg>
                    </a>
                    
                    {/* Snapchat */}
                    <a href="#" aria-label="Snapchat" className="text-slate-900 hover:text-sky-600 transition-transform hover:scale-110 active:scale-95 duration-150">
                      <svg className="w-5 h-5 fill-current" viewBox="0 0 24 24">
                        <path d="M12.03 2c-3.15 0-5.75 1.58-5.8 4.67 0 1.25.75 2.12 1.25 2.62a1.37 1.37 0 01.38.88c0 .28-.15.42-.42.6a3.83 3.83 0 00-1.87 2.37 2 2 0 00.35 1.75c.37.5.95.75 1.8.75a6.52 6.52 0 001.37-.18c.32-.08.5-.02.63.15.53.67 1.25 1.38 2.3 1.38 1.03 0 1.75-.7 2.28-1.37a.8.8 0 01.63-.16 6.52 6.52 0 001.37.17c.85 0 1.43-.25 1.8-.75a2 2 0 00.35-1.75 3.83 3.83 0 00-1.87-2.37c-.27-.18-.42-.32-.42-.6a1.37 1.37 0 01.38-.88c.5-.5 1.25-1.37 1.25-2.62C17.78 3.58 15.18 2 12.03 2z" />
                      </svg>
                    </a>
                    
                    {/* TikTok */}
                    <a href="#" aria-label="TikTok" className="text-slate-900 hover:text-sky-600 transition-transform hover:scale-110 active:scale-95 duration-150">
                      <svg className="w-5 h-5 fill-current" viewBox="0 0 24 24">
                        <path d="M12.525.02c1.31 0 2.58.33 3.7.96v4.61a5.61 5.61 0 01-3.16-.96v8.44c0 3.06-2.48 5.54-5.54 5.54S2 16.13 2 13.07s2.48-5.54 5.54-5.54c.48 0 .94.06 1.38.18v4.46c-.4-.14-.82-.2-1.38-.2-1.93 0-3.5 1.57-3.5 3.5s1.57 3.5 3.5 3.5 3.5-1.57 3.5-3.5V0h3.485z" />
                      </svg>
                    </a>
                    
                    {/* Twitter */}
                    <a href="#" aria-label="Twitter" className="text-slate-900 hover:text-sky-600 transition-transform hover:scale-110 active:scale-95 duration-150">
                      <svg className="w-5 h-5 fill-current" viewBox="0 0 24 24">
                        <path d="M23.953 4.57a10 10 0 01-2.825.775 4.958 4.958 0 002.163-2.723c-.951.555-2.005.959-3.127 1.184a4.92 4.92 0 00-8.384 4.482C7.69 8.095 4.067 6.13 1.64 3.162a4.822 4.822 0 00-.666 2.475c0 1.71.87 3.213 2.188 4.096a4.904 4.904 0 01-2.228-.616v.06a4.923 4.923 0 003.946 4.827 4.996 4.996 0 01-2.212.085 4.936 4.936 0 004.604 3.417 9.867 9.867 0 01-6.102 2.105c-.39 0-.779-.023-1.17-.067a13.995 13.995 0 007.557 2.209c9.053 0 13.998-7.496 13.998-13.985 0-.21 0-.42-.015-.63A9.935 9.935 0 0024 4.59z" />
                      </svg>
                    </a>
                  </div>

                  {/* 5. Home Indicator Bar */}
                  <div className="w-20 h-1 bg-slate-900/40 rounded-full mx-auto mt-4 mb-1" />
                </div>

              </div>

            </div>
          </div>
        </div>

      </div>
    </section>
  );
}
