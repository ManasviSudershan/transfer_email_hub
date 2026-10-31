using System.Text.Json;
using TransferAgent.Agents;
using TransferAgent.Data;

namespace TransferAgent.Worker;

public static class OutcomeDerivation
{
    public static async Task RunAsync(CatalogRepository repo, OutcomeDeriver deriver, bool force)
    {
        var courses = await repo.GetBuCoursesAsync(onlyMissingOutcomes: !force);
        int inTok = 0, outTok = 0;

        foreach (var c in courses)
        {
            var d = await deriver.DeriveAsync(c.Code, c.Title, c.Description, c.Prerequisites);
            await repo.SaveOutcomesAsync(c.Code, JsonSerializer.Serialize(d.Outcomes));
            inTok += d.InputTokens; outTok += d.OutputTokens;
            Console.WriteLine($"{c.Code}: {d.Outcomes.Count} outcomes");
        }

        Console.WriteLine($"Derived outcomes for {courses.Count} courses; tokens in/out {inTok}/{outTok}");
    }
}
