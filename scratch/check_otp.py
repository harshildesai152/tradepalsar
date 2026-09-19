import os, pyotp
secret = os.getenv('ANGEL_TOTP_SECRET')
if not secret:
    print('ENV variable ANGEL_TOTP_SECRET not set')
else:
    try:
        otp = pyotp.TOTP(secret).now()
        print(f'Secret: {secret}\nGenerated OTP: {otp}')
    except Exception as e:
        print(f'Error generating OTP: {e}')
