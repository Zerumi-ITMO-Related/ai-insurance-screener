FROM eclipse-temurin:21-jdk AS build
WORKDIR /workspace
COPY . .
RUN ./gradlew --no-daemon clean installDist

FROM eclipse-temurin:21-jre
WORKDIR /app
RUN groupadd --system app && useradd --system --uid 10001 --gid app app
COPY --from=build --chown=app:app /workspace/build/install/insurance-screener-backend/ ./
USER app
EXPOSE 8080
ENTRYPOINT ["./bin/insurance-screener-backend"]
