"use client";

import { useState } from "react";
import { apiPost, setCookie, AUTH_MESSAGES } from "@/lib/api";
import { useAuthStore } from "@/store/useAuthStore";

export function useAuthActions() {
  const setAccessToken = useAuthStore((state) => state.setAccessToken);
  const [authMode, setAuthMode] = useState("login"); // "login", "register", "forgot"
  const isRegister = authMode === "register";
  const isForgot = authMode === "forgot";

  const [isLoading, setIsLoading] = useState(false);
  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [registerEmail, setRegisterEmail] = useState("");
  const [registerPassword, setRegisterPassword] = useState("");
  const [registerOtp, setRegisterOtp] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [otpLoading, setOtpLoading] = useState(false);

  // Forgot Password States
  const [forgotEmail, setForgotEmail] = useState("");
  const [forgotNewPassword, setForgotNewPassword] = useState("");
  const [forgotOtp, setForgotOtp] = useState("");
  const [forgotOtpSent, setForgotOtpSent] = useState(false);
  const [forgotOtpLoading, setForgotOtpLoading] = useState(false);
  const [showForgotNewPassword, setShowForgotNewPassword] = useState(false);

  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const handleLoginSubmit = async (e) => {
    e.preventDefault();
    setIsLoading(true);
    setError("");
    setSuccess("");
    try {
      const data = await apiPost("/api/auth/login", {
        email: loginEmail,
        password: loginPassword,
      });

      const token = data.token || data.accessToken || data.access_token || data.data?.token || data.data?.accessToken;
      if (token) {
        if (typeof window !== "undefined") {
          localStorage.removeItem("explicit_logout");
        }
        setAccessToken(token);
        setCookie("logged_in", "true", 30);
      }

      const refreshToken = data.refreshToken || data.refresh_token || data.data?.refreshToken;
      if (refreshToken) {
        setCookie("refresh_token", refreshToken, 30);
        setCookie("refreshToken", refreshToken, 30);
      }

      setSuccess(data.message || data.msg || AUTH_MESSAGES.login.success);
      setTimeout(() => {
        window.location.href = "/oianalytics";
      }, 800);
    } catch (err) {
      setError(err.message);
    } finally {
      setIsLoading(false);
    }
  };

  const handleSendOtp = async () => {
    if (!registerEmail) {
      setError(AUTH_MESSAGES.validation.emailRequired);
      return;
    }
    setOtpLoading(true);
    setError("");
    setSuccess("");
    try {
      const data = await apiPost("/api/auth/send-otp", { email: registerEmail });
      setOtpSent(true);
      setSuccess(data.message || data.msg || AUTH_MESSAGES.otp.success);
    } catch (err) {
      setError(err.message);
    } finally {
      setOtpLoading(false);
    }
  };

  const handleRegisterSubmit = async (e) => {
    e.preventDefault();
    if (!registerOtp) {
      setError(AUTH_MESSAGES.validation.otpRequired);
      return;
    }
    setIsLoading(true);
    setError("");
    setSuccess("");
    try {
      const data = await apiPost("/api/auth/register", {
        email: registerEmail,
        otp: registerOtp,
        password: registerPassword,
      });
      setSuccess(data.message || data.msg || AUTH_MESSAGES.register.success);
      setAuthMode("login");
      // Clear registration form states
      setRegisterEmail("");
      setRegisterPassword("");
      setRegisterOtp("");
      setOtpSent(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setIsLoading(false);
    }
  };

  const handleForgotSendOtp = async () => {
    if (!forgotEmail) {
      setError(AUTH_MESSAGES.validation.emailRequired);
      return;
    }
    setForgotOtpLoading(true);
    setError("");
    setSuccess("");
    try {
      const data = await apiPost("/api/auth/send-otp", { email: forgotEmail, purpose: "forget" });
      setForgotOtpSent(true);
      setSuccess(data.message || data.msg || AUTH_MESSAGES.otp.success);
    } catch (err) {
      setError(err.message);
    } finally {
      setForgotOtpLoading(false);
    }
  };

  const handleForgotSubmit = async (e) => {
    e.preventDefault();
    if (!forgotOtp) {
      setError(AUTH_MESSAGES.validation.otpRequired);
      return;
    }
    setIsLoading(true);
    setError("");
    setSuccess("");
    try {
      const data = await apiPost("/api/auth/forget", {
        email: forgotEmail,
        otp: forgotOtp,
        new_password: forgotNewPassword,
      });
      setSuccess(data.message || data.msg || "Password reset successful! You can now sign in.");
      setAuthMode("login");
      // Clear forgot states
      setForgotEmail("");
      setForgotNewPassword("");
      setForgotOtp("");
      setForgotOtpSent(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setIsLoading(false);
    }
  };

  const switchTab = (mode) => {
    if (mode === true) {
      setAuthMode("register");
    } else if (mode === false) {
      setAuthMode("login");
    } else {
      setAuthMode(mode);
    }
    setError("");
    setSuccess("");
    setShowLoginPassword(false);
    setShowRegisterPassword(false);
    setShowForgotNewPassword(false);
  };

  const [showLoginPassword, setShowLoginPassword] = useState(false);
  const [showRegisterPassword, setShowRegisterPassword] = useState(false);

  const toggleLoginPassword = () => setShowLoginPassword((prev) => !prev);
  const toggleRegisterPassword = () => setShowRegisterPassword((prev) => !prev);
  const toggleForgotNewPassword = () => setShowForgotNewPassword((prev) => !prev);

  return {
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
    setError,
    success,
    setSuccess,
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
  };
}
