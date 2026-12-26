"use client";

import React from "react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { useAuthActions } from "./useAuthActions";

export default function LoginPage() {
  const {
    isRegister,
    isLoading,
    loginEmail,
    setLoginEmail,
    loginPassword,
    setLoginPassword,
    registerEmail,
    setRegisterEmail,
    registerPassword,
    setRegisterPassword,
    registerOtp,
    setRegisterOtp,
    otpSent,
    error,
    success,
    otpLoading,
    handleLoginSubmit,
    handleSendOtp,
    handleRegisterSubmit,
    isForgot,
    forgotEmail,
    setForgotEmail,
    forgotNewPassword,
    setForgotNewPassword,
    forgotOtp,
    setForgotOtp,
    forgotOtpSent,
    forgotOtpLoading,
    showForgotNewPassword,
    toggleForgotNewPassword,
    handleForgotSendOtp,
    handleForgotSubmit,
    switchTab,
    showLoginPassword,
    showRegisterPassword,
    toggleLoginPassword,
    toggleRegisterPassword,
  } = useAuthActions();

  return (
    <div className="min-h-screen w-full bg-white flex text-neutral-900 overflow-hidden font-sans">
      
      {/* Left panel: Auth forms */}
      <div className="w-full lg:w-1/2 flex flex-col justify-between p-8 sm:p-12 md:p-16 relative bg-white z-10">
        
        {/* Brand Logo header with Back Arrow and Company Logo */}
        <div className="flex items-center justify-between w-full select-none pb-4 border-b border-neutral-100">
          <Link 
            href="/"
            className="inline-flex items-center justify-center p-2 rounded-lg border border-neutral-200 hover:bg-neutral-100 text-neutral-500 hover:text-neutral-900 transition cursor-pointer"
            title="Back to Home"
          >
            <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
              <path strokeLinecap="round" strokeLinejoin="round" d="M10 19l-7-7m0 0l7-7m-7 7h18" />
            </svg>
          </Link>
          
          <img
            src="/logo.png"
            alt="Company Logo"
            className="h-16 w-auto object-contain mr-8"
          />
          
          {/* Spacer to align logo cleanly */}
          <div className="w-4 hidden sm:block" />
        </div>

        {/* Form container container */}
        <div className="my-auto w-full max-w-[420px] mx-auto pt-6 pb-8">
          
          {/* Animated Tab Switcher */}
          <div className="relative flex bg-neutral-100 p-1 rounded-xl w-full max-w-[280px] mx-auto mb-8 border border-neutral-200">
            <div 
              className="absolute top-1 bottom-1 bg-white rounded-lg shadow-sm transition-all duration-300 ease-out border border-neutral-200/50"
              style={{
                left: isRegister ? "50%" : "4px",
                width: "calc(50% - 4px)",
                opacity: isForgot ? 0 : 1
              }}
            />
            <button 
              type="button"
              onClick={() => switchTab(false)}
              className={cn(
                "relative z-10 w-1/2 py-1.5 text-xs font-bold transition-colors cursor-pointer select-none focus:outline-none",
                !isRegister && !isForgot ? "text-neutral-900" : "text-neutral-500 hover:text-neutral-900"
              )}
            >
              Sign In
            </button>
            <button 
              type="button"
              onClick={() => switchTab(true)}
              className={cn(
                "relative z-10 w-1/2 py-1.5 text-xs font-bold transition-colors cursor-pointer select-none focus:outline-none",
                isRegister ? "text-neutral-900" : "text-neutral-500 hover:text-neutral-900"
              )}
            >
              Create Account
            </button>
          </div>

          {/* Heading */}
          <div className="text-center mb-6">
            <h2 className="text-2xl font-black tracking-tight text-neutral-900 font-display">
              {isForgot 
                ? "Reset your password." 
                : isRegister 
                  ? "Start trading with edge." 
                  : "Welcome back."}
            </h2>
            <p className="text-xs text-neutral-500 mt-1 font-semibold">
              {isForgot 
                ? "Enter your email and OTP to configure a new password." 
                : isRegister 
                  ? "Sign up to access advanced options metrics." 
                  : "Sign in to access your trading dashboard."}
            </p>
          </div>

          {/* Sliding forms wrapper */}
          <div className="relative overflow-hidden w-full h-[470px]">
            
            <div 
              className="flex w-[300%] h-full transition-transform duration-500 ease-in-out"
              style={{
                transform: isForgot 
                  ? "translateX(-66.666%)" 
                  : isRegister 
                    ? "translateX(-33.333%)" 
                    : "translateX(0%)"
              }}
            >
              {/* Form 1: Sign In */}
              <form onSubmit={handleLoginSubmit} className="w-1/3 h-full flex flex-col justify-start px-1 space-y-4">
                {error && (
                  <div className="p-2.5 text-xs text-rose-600 bg-rose-50 border border-rose-100 rounded-lg flex items-start gap-2">
                    <svg className="w-4 h-4 mt-0.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                    </svg>
                    <span>{error}</span>
                  </div>
                )}
                {success && (
                  <div className="p-2.5 text-xs text-emerald-700 bg-emerald-50 border border-emerald-100 rounded-lg flex items-start gap-2">
                    <svg className="w-4 h-4 mt-0.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                    </svg>
                    <span>{success}</span>
                  </div>
                )}

                <div className="space-y-1">
                  <label className="text-[10px] font-bold text-neutral-600 uppercase tracking-wider">
                    Email Address
                  </label>
                  <input 
                    type="email"
                    required
                    value={loginEmail}
                    onChange={(e) => setLoginEmail(e.target.value)}
                    placeholder="name@company.com" 
                    className="w-full border border-neutral-300 focus:border-primary rounded-lg px-3.5 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-primary/10 transition bg-white text-black font-medium"
                  />
                </div>

                <div className="space-y-1">
                  <div className="flex items-center justify-between">
                    <label className="text-[10px] font-bold text-neutral-600 uppercase tracking-wider">
                      Password
                    </label>
                    <button
                      type="button"
                      onClick={() => switchTab("forgot")}
                      className="text-[10px] font-bold text-primary hover:underline focus:outline-none cursor-pointer"
                    >
                      Forgot Password?
                    </button>
                  </div>
                  <div className="relative">
                    <input 
                      type={showLoginPassword ? "text" : "password"}
                      required
                      value={loginPassword}
                      onChange={(e) => setLoginPassword(e.target.value)}
                      placeholder="••••••••" 
                      className="w-full border border-neutral-300 focus:border-primary rounded-lg pl-3.5 pr-10 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-primary/10 transition bg-white text-black font-medium"
                    />
                    <button
                      type="button"
                      onClick={toggleLoginPassword}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-neutral-400 hover:text-neutral-600 focus:outline-none cursor-pointer p-0.5"
                    >
                      {showLoginPassword ? (
                        <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M13.875 18.825A10.05 10.05 0 0112 19c-4.478 0-8.268-2.943-9.543-7a9.97 9.97 0 011.563-3.029m5.858.908a3 3 0 114.243 4.243M9.878 9.878l4.242 4.242M9.88 9.88l-3.29-3.29m7.532 7.532l3.29 3.29M3 3l3.59 3.59m0 0A9.953 9.953 0 0112 5c4.478 0 8.268 2.943 9.543 7a10.025 10.025 0 01-4.132 5.411m0 0L21 21" />
                        </svg>
                      ) : (
                        <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                          <path strokeLinecap="round" strokeLinejoin="round" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                        </svg>
                      )}
                    </button>
                  </div>
                </div>

                <div className="flex items-center">
                  <input 
                    id="remember" 
                    type="checkbox" 
                    className="h-3.5 w-3.5 rounded border-neutral-300 text-primary focus:ring-primary/20 bg-white"
                  />
                  <label htmlFor="remember" className="ml-2 text-xs font-semibold text-neutral-600 cursor-pointer select-none">
                    Keep me signed in on this device
                  </label>
                </div>

                <button 
                  type="submit" 
                  disabled={isLoading}
                  className="w-full bg-neutral-900 hover:bg-neutral-850 text-white! rounded-lg py-2.5 text-xs font-bold! transition flex items-center justify-center gap-2 cursor-pointer shadow-sm disabled:opacity-50"
                >
                  {isLoading ? (
                    <svg className="animate-spin h-4 w-4 text-white" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                    </svg>
                  ) : "Sign In"}
                </button>
              </form>

              {/* Form 2: Register */}
              <form onSubmit={handleRegisterSubmit} className="w-1/3 h-full flex flex-col justify-start px-1 space-y-2.5">
                {error && (
                  <div className="p-2 text-xs text-rose-600 bg-rose-50 border border-rose-100 rounded-lg flex items-start gap-2">
                    <svg className="w-4 h-4 mt-0.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                    </svg>
                    <span className="leading-tight">{error}</span>
                  </div>
                )}
                {success && (
                  <div className="p-2 text-xs text-emerald-700 bg-emerald-50 border border-emerald-100 rounded-lg flex items-start gap-2">
                    <svg className="w-4 h-4 mt-0.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                    </svg>
                    <span className="leading-tight">{success}</span>
                  </div>
                )}


                <div className="space-y-0.5">
                  <label className="text-[10px] font-bold text-neutral-600 uppercase tracking-wider">
                    Email ID
                  </label>
                  <input 
                    type="email"
                    required
                    value={registerEmail}
                    onChange={(e) => setRegisterEmail(e.target.value)}
                    placeholder="name@company.com" 
                    className="w-full border border-neutral-300 focus:border-primary rounded-lg px-3.5 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-primary/10 transition bg-white text-black font-medium"
                  />
                  <div className="flex justify-between items-center px-0.5 mt-0.5">
                    <button 
                      type="button"
                      onClick={handleSendOtp}
                      disabled={otpLoading}
                      className="text-[10px] font-bold text-primary hover:underline focus:outline-none cursor-pointer disabled:opacity-50 animate-pulse-slow"
                    >
                      {otpLoading ? "Sending OTP..." : (otpSent ? "Resend OTP" : "Send OTP")}
                    </button>
                    {otpSent && !otpLoading && (
                      <span className="text-[9px] font-bold text-emerald-600 dark:text-emerald-500 font-mono">
                        OTP sent successfully!
                      </span>
                    )}
                  </div>
                </div>

                <div className="space-y-0.5">
                  <label className="text-[10px] font-bold text-neutral-600 uppercase tracking-wider">
                    6-Digit OTP
                  </label>
                  <input 
                    type="text"
                    required
                    maxLength={6}
                    pattern="\d{6}"
                    value={registerOtp}
                    onChange={(e) => setRegisterOtp(e.target.value.replace(/\D/g, ""))}
                    placeholder="123456" 
                    className="w-full border border-neutral-300 focus:border-primary rounded-lg px-3.5 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-primary/10 transition bg-white text-black font-medium tracking-widest font-mono text-center"
                  />
                </div>

                <div className="space-y-0.5">
                  <label className="text-[10px] font-bold text-neutral-600 uppercase tracking-wider">
                    Password
                  </label>
                  <div className="relative">
                    <input 
                      type={showRegisterPassword ? "text" : "password"}
                      required
                      value={registerPassword}
                      onChange={(e) => setRegisterPassword(e.target.value)}
                      placeholder="••••••••" 
                      className="w-full border border-neutral-300 focus:border-primary rounded-lg pl-3.5 pr-10 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-primary/10 transition bg-white text-black font-medium"
                    />
                    <button
                      type="button"
                      onClick={toggleRegisterPassword}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-neutral-400 hover:text-neutral-600 focus:outline-none cursor-pointer p-0.5"
                    >
                      {showRegisterPassword ? (
                        <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M13.875 18.825A10.05 10.05 0 0112 19c-4.478 0-8.268-2.943-9.543-7a9.97 9.97 0 011.563-3.029m5.858.908a3 3 0 114.243 4.243M9.878 9.878l4.242 4.242M9.88 9.88l-3.29-3.29m7.532 7.532l3.29 3.29M3 3l3.59 3.59m0 0A9.953 9.953 0 0112 5c4.478 0 8.268 2.943 9.543 7a10.025 10.025 0 01-4.132 5.411m0 0L21 21" />
                        </svg>
                      ) : (
                        <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                          <path strokeLinecap="round" strokeLinejoin="round" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                        </svg>
                      )}
                    </button>
                  </div>
                </div>

                <div className="flex items-center pt-0.5">
                  <input 
                    id="terms" 
                    type="checkbox" 
                    required
                    className="h-3.5 w-3.5 rounded border-neutral-300 text-primary focus:ring-primary/20 bg-white"
                  />
                  <label htmlFor="terms" className="ml-2 text-xs font-semibold text-neutral-600 cursor-pointer select-none">
                    I agree to the <a href="#" className="text-primary hover:underline font-bold">Terms</a> & <a href="#" className="text-primary hover:underline font-bold">Privacy</a>
                  </label>
                </div>

                <button 
                  type="submit" 
                  disabled={isLoading}
                  className="w-full bg-neutral-900 hover:bg-neutral-850 text-white! rounded-lg py-2.5 text-xs font-bold! transition flex items-center justify-center gap-2 cursor-pointer shadow-sm disabled:opacity-50"
                >
                  {isLoading ? (
                    <svg className="animate-spin h-4 w-4 text-white" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                    </svg>
                  ) : "Create Account"}
                </button>
              </form>

              {/* Form 3: Forgot Password */}
              <form onSubmit={handleForgotSubmit} className="w-1/3 h-full flex flex-col justify-start px-1 space-y-2.5">
                {error && (
                  <div className="p-2 text-xs text-rose-600 bg-rose-50 border border-rose-100 rounded-lg flex items-start gap-2">
                    <svg className="w-4 h-4 mt-0.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                    </svg>
                    <span className="leading-tight">{error}</span>
                  </div>
                )}
                {success && (
                  <div className="p-2 text-xs text-emerald-700 bg-emerald-50 border border-emerald-100 rounded-lg flex items-start gap-2">
                    <svg className="w-4 h-4 mt-0.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                    </svg>
                    <span className="leading-tight">{success}</span>
                  </div>
                )}

                <div className="space-y-0.5">
                  <label className="text-[10px] font-bold text-neutral-600 uppercase tracking-wider">
                    Email ID
                  </label>
                  <input 
                    type="email"
                    required
                    value={forgotEmail}
                    onChange={(e) => setForgotEmail(e.target.value)}
                    placeholder="name@company.com" 
                    className="w-full border border-neutral-300 focus:border-primary rounded-lg px-3.5 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-primary/10 transition bg-white text-black font-medium"
                  />
                  <div className="flex justify-between items-center px-0.5 mt-0.5">
                    <button 
                      type="button"
                      onClick={handleForgotSendOtp}
                      disabled={forgotOtpLoading}
                      className="text-[10px] font-bold text-primary hover:underline focus:outline-none cursor-pointer disabled:opacity-50"
                    >
                      {forgotOtpLoading ? "Sending OTP..." : (forgotOtpSent ? "Resend OTP" : "Send OTP")}
                    </button>
                    {forgotOtpSent && !forgotOtpLoading && (
                      <span className="text-[9px] font-bold text-emerald-600 dark:text-emerald-500 font-mono">
                        OTP sent!
                      </span>
                    )}
                  </div>
                </div>

                <div className="space-y-0.5">
                  <label className="text-[10px] font-bold text-neutral-600 uppercase tracking-wider">
                    6-Digit OTP
                  </label>
                  <input 
                    type="text"
                    required
                    maxLength={6}
                    pattern="\d{6}"
                    value={forgotOtp}
                    onChange={(e) => setForgotOtp(e.target.value.replace(/\D/g, ""))}
                    placeholder="123456" 
                    className="w-full border border-neutral-300 focus:border-primary rounded-lg px-3.5 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-primary/10 transition bg-white text-black font-medium tracking-widest font-mono text-center"
                  />
                </div>

                <div className="space-y-0.5">
                  <label className="text-[10px] font-bold text-neutral-600 uppercase tracking-wider">
                    New Password
                  </label>
                  <div className="relative">
                    <input 
                      type={showForgotNewPassword ? "text" : "password"}
                      required
                      value={forgotNewPassword}
                      onChange={(e) => setForgotNewPassword(e.target.value)}
                      placeholder="••••••••" 
                      className="w-full border border-neutral-300 focus:border-primary rounded-lg pl-3.5 pr-10 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-primary/10 transition bg-white text-black font-medium"
                    />
                    <button
                      type="button"
                      onClick={toggleForgotNewPassword}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-neutral-400 hover:text-neutral-600 focus:outline-none cursor-pointer p-0.5"
                    >
                      {showForgotNewPassword ? (
                        <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M13.875 18.825A10.05 10.05 0 0112 19c-4.478 0-8.268-2.943-9.543-7a9.97 9.97 0 011.563-3.029m5.858.908a3 3 0 114.243 4.243M9.878 9.878l4.242 4.242M9.88 9.88l-3.29-3.29m7.532 7.532l3.29 3.29M3 3l3.59 3.59m0 0A9.953 9.953 0 0112 5c4.478 0 8.268 2.943 9.543 7a10.025 10.025 0 01-4.132 5.411m0 0L21 21" />
                        </svg>
                      ) : (
                        <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                          <path strokeLinecap="round" strokeLinejoin="round" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                        </svg>
                      )}
                    </button>
                  </div>
                </div>

                <div className="flex justify-end pt-0.5">
                  <button
                    type="button"
                    onClick={() => switchTab("login")}
                    className="text-[10px] font-bold text-primary hover:underline focus:outline-none cursor-pointer"
                  >
                    Back to Sign In
                  </button>
                </div>

                <button 
                  type="submit" 
                  disabled={isLoading}
                  className="w-full bg-neutral-900 hover:bg-neutral-850 text-white! rounded-lg py-2.5 text-xs font-bold! transition flex items-center justify-center gap-2 cursor-pointer shadow-sm disabled:opacity-50"
                >
                  {isLoading ? (
                    <svg className="animate-spin h-4 w-4 text-white" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                    </svg>
                  ) : "Reset Password"}
                </button>
              </form>

            </div>

          </div>

        </div>

        {/* Footer notes */}
        <div className="flex items-center justify-between text-[10px] font-bold text-neutral-400 uppercase select-none">
          <span>orbit platforms inc. © 2026</span>
          <span className="font-mono">v2.0.0</span>
        </div>

      </div>

      {/* Right panel: Showcase layout with generated image */}
      <div className="hidden lg:flex w-1/2 bg-neutral-50 border-l border-neutral-200 relative items-center justify-center p-12 overflow-hidden select-none">
        
        {/* Abstract background ambient grid decoration */}
        <div 
          className="absolute inset-0 opacity-40 pointer-events-none"
          style={{
            backgroundImage: "linear-gradient(to right, #e5e5e5 1px, transparent 1px), linear-gradient(to bottom, #e5e5e5 1px, transparent 1px)",
            backgroundSize: "32px 32px"
          }}
        />

        {/* Image wrapper card */}
        <div className="relative z-10 w-full max-w-[560px] bg-white border border-neutral-200 rounded-2xl shadow-2xl p-3 flex flex-col">
          {/* Mock browser chrome dots */}
          <div className="flex items-center gap-1.5 pb-3 px-1 border-b border-neutral-100 mb-2">
            <span className="h-2.5 w-2.5 rounded-full bg-neutral-200" />
            <span className="h-2.5 w-2.5 rounded-full bg-neutral-200" />
            <span className="h-2.5 w-2.5 rounded-full bg-neutral-200" />
            <span className="text-[9px] font-bold text-neutral-400 font-mono tracking-wider ml-2 uppercase">Orbit Trading Workspace</span>
          </div>
          {/* Beautiful generated dashboard showcase illustration */}
          <img 
            src="/auth_showcase.png" 
            alt="Orbit Professional Dashboard Interface" 
            className="w-full h-auto object-cover rounded-lg border border-neutral-100"
          />
        </div>

      </div>

    </div>
  );
}
