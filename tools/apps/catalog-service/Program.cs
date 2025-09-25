using Confluent.Kafka;
using Microsoft.AspNetCore.Diagnostics;
using Microsoft.AspNetCore.Mvc;
using System.Text.Json;

namespace Company.CatalogService;

public record Product(string Id, string Name, decimal Price);

var builder = WebApplication.CreateBuilder(args);

// Structured console logging
builder.Logging.ClearProviders();
builder.Logging.AddConsole();

// Kafka config from env (Vault-injected)
var kafkaBootstrap = Environment.GetEnvironmentVariable("Kafka__BootstrapServers") ?? "demo-cluster-kafka-bootstrap.platform:9092";
var kafkaUser      = Environment.GetEnvironmentVariable("Kafka__Sasl__Username");
var kafkaPass      = Environment.GetEnvironmentVariable("Kafka__Sasl__Password");
var securityProto  = Environment.GetEnvironmentVariable("Kafka__SecurityProtocol") ?? "PLAINTEXT";
var saslMech       = Environment.GetEnvironmentVariable("Kafka__Sasl__Mechanism") ?? "PLAIN";
var topic          = Environment.GetEnvironmentVariable("Kafka__Topic") ?? "catalog.product.created.v1";

builder.Services.AddSingleton<IProducer<string, string>>(_ => {
    var cfg = new ProducerConfig {
        BootstrapServers = kafkaBootstrap,
        Acks = Acks.All,
    };
    if (!string.Equals(securityProto, "PLAINTEXT", StringComparison.OrdinalIgnoreCase)) {
        cfg.SecurityProtocol = Enum.TryParse<SecurityProtocol>(securityProto, true, out var sp) ? sp : SecurityProtocol.SaslSsl;
        cfg.SaslMechanism = Enum.TryParse<SaslMechanism>(saslMech, true, out var sm) ? sm : SaslMechanism.Plain;
        cfg.SaslUsername = kafkaUser;
        cfg.SaslPassword = kafkaPass;
        cfg.SslEndpointIdentificationAlgorithm = SslEndpointIdentificationAlgorithm.Https;
    }
    return new ProducerBuilder<string, string>(cfg).Build();
});

builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen(c => {
    c.SwaggerDoc("v1", new() { Title = "catalog-service", Version = "v1" });
});

var app = builder.Build();

// Global 500 handler
app.UseExceptionHandler(errorApp => {
    errorApp.Run(async context => {
        var feature = context.Features.Get<IExceptionHandlerPathFeature>();
        var problem = new ProblemDetails {
            Status = 500,
            Title  = "Internal Server Error",
            Detail = feature?.Error.Message ?? "Something went wrong"
        };
        context.Response.StatusCode = 500;
        context.Response.ContentType = "application/json";
        await context.Response.WriteAsJsonAsync(problem);
    });
});

// Simple trace header
app.Use(async (ctx, next) => {
    ctx.Response.Headers["x-trace-id"] = ctx.TraceIdentifier;
    await next();
});

app.UseSwagger();
app.UseSwaggerUI();

app.MapGet("/healthz", () => Results.Ok(new { status = "ok" }));

var products = new Dictionary<string, Product>();

// Create product -> publish event to Kafka
app.MapPost("/api/products", async ([FromBody] Product product,
                                    IProducer<string, string> producer,
                                    ILoggerFactory lf) =>
{
    var log = lf.CreateLogger("catalog-service");
    if (string.IsNullOrWhiteSpace(product.Id) || string.IsNullOrWhiteSpace(product.Name))
        return Results.BadRequest(new { error = "Id and Name are required." });

    products[product.Id] = product;

    var evt = JsonSerializer.Serialize(new {
        type = "catalog.product.created",
        v    = 1,
        ts   = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(),
        product
    });

    await producer.ProduceAsync(topic, new Message<string, string> { Key = product.Id, Value = evt });
    log.LogInformation("Published catalog.product.created.v1 for {Id}", product.Id);

    return Results.Created($"/api/products/{product.Id}", product);
});

app.MapGet("/api/products/{id}", (string id) =>
    products.TryGetValue(id, out var p) ? Results.Ok(p) : Results.NotFound()
);

app.Run();
