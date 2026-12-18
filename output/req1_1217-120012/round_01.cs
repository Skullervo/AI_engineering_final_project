using System;
using System.Linq;
using System.Text;
using System.Collections.Generic;
using System.Windows;
using VMS.TPS.Common.Model.API;
using VMS.TPS.Common.Model.Types;

namespace VMS.TPS
{
    public class Script
    {
        public Script() { }

        public void Execute(ScriptContext context)
        {
            List<PlanningItem> items = new List<PlanningItem>();

            if (context.PlansInScope != null)
            {
                foreach (PlanSetup plan in context.PlansInScope)
                {
                    if (plan != null) items.Add(plan);
                }
            }

            if (context.PlanSumsInScope != null)
            {
                foreach (PlanSum sum in context.PlanSumsInScope)
                {
                    if (sum != null) items.Add(sum);
                }
            }

            if (items.Count == 0)
            {
                MessageBox.Show("No open plans or plan sums found.");
                return;
            }

            StringBuilder resultText = new StringBuilder();

            foreach (PlanningItem item in items)
            {
                string itemDisplayName = item.Id;
                
                if (item.StructureSet == null)
                {
                    resultText.AppendLine(string.Format("{0}: No associated structure set.", itemDisplayName));
                    continue;
                }

                List<string> targetStructureIds = new List<string>();
                foreach (Structure s in item.StructureSet.Structures)
                {
                    if (s == null) continue;
                    
                    string type = s.DicomType;
                    if (type == "PTV" || type == "CTV" || type == "GTV")
                    {
                        targetStructureIds.Add(s.Id);
                    }
                }

                if (targetStructureIds.Count == 0)
                {
                    resultText.AppendLine(string.Format("{0}: No target structures found.", itemDisplayName));
                }
                else
                {
                    resultText.AppendLine(string.Format("{0}: {1}", itemDisplayName, string.Join(", ", targetStructureIds)));
                }
            }

            MessageBox.Show(resultText.ToString());
        }
    }
}
