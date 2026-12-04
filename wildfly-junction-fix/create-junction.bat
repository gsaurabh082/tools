@echo off
rem Creates C:\dw2 as a junction to devstation2. Works around the space in
rem "OneDrive - GE HealthCare" breaking WildFly's trust-store URL building:
rem   java.lang.RuntimeException: Illegal character in query at index 80:
rem   tcp://127.0.0.1:61617?sslEnabled=true&trustStorePath=...&verifyHost=false
rem
rem jboss.server.config.dir resolves from wherever standalone.bat is launched
rem from, so launching through C:\dw2\... instead of the OneDrive path makes
rem every "${jboss.server.config.dir}/dosewatch.ts" property (Artemis,
rem RabbitMQ, media SSL) resolve to a space-free path.
rem
rem Safe to re-run - does nothing if the junction already exists.

set TARGET=C:\Users\250020392\project\devstation2
set LINK=C:\dw2

if exist "%LINK%" (
    echo %LINK% already exists - skipping.
) else (
    echo Creating junction %LINK% -^> "%TARGET%"
    mklink /J "%LINK%" "%TARGET%"
)
