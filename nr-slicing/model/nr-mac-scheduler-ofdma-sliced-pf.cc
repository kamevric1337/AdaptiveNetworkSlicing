// SPDX-License-Identifier: GPL-2.0-only

#include "nr-mac-scheduler-ofdma-sliced-pf.h"

#include "ns3/boolean.h"
#include "ns3/log.h"
#include "ns3/simulator.h"

#include <algorithm>
#include <numeric>
#include <set>

namespace ns3
{

NS_LOG_COMPONENT_DEFINE("NrMacSchedulerOfdmaSlicedPf");
NS_OBJECT_ENSURE_REGISTERED(NrMacSchedulerOfdmaSlicedPf);

TypeId
NrMacSchedulerOfdmaSlicedPf::GetTypeId()
{
    static TypeId tid =
        TypeId("ns3::NrMacSchedulerOfdmaSlicedPf")
            .SetParent<NrMacSchedulerOfdmaPF>()
            .SetGroupName("NrSlicing")
            .AddConstructor<NrMacSchedulerOfdmaSlicedPf>()
            .AddAttribute("SliceHarqRetx",
                          "Place DL HARQ retransmissions inside the block of the UE's slice, on "
                          "the same symbols as new data (counted in the quota). If false, use "
                          "the 5G-LENA default: retransmissions on their own symbols before new "
                          "data, blocking the slot for every slice",
                          BooleanValue(true),
                          MakeBooleanAccessor(&NrMacSchedulerOfdmaSlicedPf::m_sliceHarqRetx),
                          MakeBooleanChecker())
            .AddTraceSource("SliceAllocation",
                            "Per-slot DL RBG quota and RBGs used by new data, per slice",
                            MakeTraceSourceAccessor(
                                &NrMacSchedulerOfdmaSlicedPf::m_sliceAllocationTrace),
                            "ns3::NrMacSchedulerOfdmaSlicedPf::SliceAllocationTracedCallback");
    return tid;
}

NrMacSchedulerOfdmaSlicedPf::NrMacSchedulerOfdmaSlicedPf()
{
    NS_LOG_FUNCTION(this);
}

void
NrMacSchedulerOfdmaSlicedPf::SetUeSlice(uint16_t rnti, uint8_t slice)
{
    NS_LOG_FUNCTION(this << rnti << +slice);
    m_ueSlice[rnti] = slice;
}

uint8_t
NrMacSchedulerOfdmaSlicedPf::GetUeSlice(uint16_t rnti) const
{
    auto it = m_ueSlice.find(rnti);
    NS_ABORT_MSG_IF(it == m_ueSlice.end(), "UE with RNTI " << rnti << " has no slice");
    return it->second;
}

void
NrMacSchedulerOfdmaSlicedPf::SetSliceQuotas(const std::vector<uint32_t>& quotas)
{
    NS_LOG_FUNCTION(this);
    NS_ABORT_MSG_IF(quotas.empty(), "At least one slice quota is required");
    m_quotas = quotas;
}

const std::vector<uint32_t>&
NrMacSchedulerOfdmaSlicedPf::GetSliceQuotas() const
{
    return m_quotas;
}

NrMacSchedulerNs3::BeamSymbolMap
NrMacSchedulerOfdmaSlicedPf::AssignDLRBG(uint32_t symAvail, const ActiveUeMap& activeDl) const
{
    NS_LOG_FUNCTION(this << symAvail);

    NS_ABORT_MSG_IF(m_quotas.empty(), "Slice quotas were not set");
    const uint32_t numRbg = GetBandwidthInRbg();
    const uint32_t totalQuota = std::accumulate(m_quotas.begin(), m_quotas.end(), 0U);
    NS_ABORT_MSG_IF(totalQuota > numRbg,
                    "Sum of slice quotas (" << totalQuota << ") exceeds the " << numRbg
                                            << " DL RBGs of the BWP");
    NS_ABORT_MSG_IF(activeDl.size() > 1,
                    "Slicing needs all UEs on a single gNB beam, but there are "
                        << activeDl.size()
                        << " active DL beams; use a quasi-omni gNB beamforming method");

    // RBGs already taken in this slot by in-block HARQ retransmissions (ScheduleDlHarq)
    const bool retxThisSlot = m_retxTime == Simulator::Now() && m_retxRbgs.size() == numRbg &&
                              m_retxUsed.size() == m_quotas.size();
    std::vector<uint32_t> used =
        retxThisSlot ? m_retxUsed : std::vector<uint32_t>(m_quotas.size(), 0);
    BeamSymbolMap symPerBeam = GetSymPerBeam(symAvail, activeDl);
    if (activeDl.empty())
    {
        m_sliceAllocationTrace(Simulator::Now(), m_quotas, used);
        return symPerBeam;
    }

    const auto& [beamId, ues] = *activeDl.begin();
    std::vector<std::vector<UePtrAndBufferReq>> uesPerSlice(m_quotas.size());
    for (const auto& ue : ues)
    {
        const uint8_t slice = GetUeSlice(ue.first->m_rnti);
        NS_ABORT_MSG_IF(slice >= m_quotas.size(),
                        "UE " << ue.first->m_rnti << " is in slice " << +slice << " but only "
                              << m_quotas.size() << " slice quotas are set");
        uesPerSlice[slice].emplace_back(ue);
    }

    // The base class reads the RBGs it may use from the DL notched mask (via GetDlBitmask).
    // Restrict that mask to one slice block at a time, run the unmodified PF on the UEs of
    // that slice, and restore the original mask afterwards.
    auto self = const_cast<NrMacSchedulerOfdmaSlicedPf*>(this);
    const std::vector<bool> originalNotchedMask = GetDlNotchedRbgMask();
    const std::vector<bool> availableRbgs = GetDlBitmask();

    uint32_t blockStart = 0;
    for (size_t slice = 0; slice < m_quotas.size(); ++slice)
    {
        const uint32_t blockEnd = blockStart + m_quotas[slice];
        if (!uesPerSlice[slice].empty())
        {
            std::vector<bool> sliceMask(numRbg, false);
            bool anyAvailable = false;
            for (uint32_t rbg = blockStart; rbg < blockEnd; ++rbg)
            {
                sliceMask[rbg] = availableRbgs[rbg] && !(retxThisSlot && m_retxRbgs[rbg]);
                anyAvailable |= sliceMask[rbg];
            }
            if (anyAvailable)
            {
                self->SetDlNotchedRbgMask(sliceMask);
                NrMacSchedulerOfdmaPF::AssignDLRBG(symAvail, {{beamId, uesPerSlice[slice]}});

                std::set<uint32_t> sliceRbgs;
                for (const auto& ue : uesPerSlice[slice])
                {
                    sliceRbgs.insert(ue.first->m_dlRBG.begin(), ue.first->m_dlRBG.end());
                }
                NS_ABORT_MSG_IF(!sliceRbgs.empty() && (*sliceRbgs.begin() < blockStart ||
                                                       *sliceRbgs.rbegin() >= blockEnd),
                                "Slice " << slice << " got RBGs outside its block [" << blockStart
                                         << ", " << blockEnd << ")");
                used[slice] += sliceRbgs.size();
            }
        }
        blockStart = blockEnd;
    }
    self->SetDlNotchedRbgMask(originalNotchedMask);

    NS_LOG_DEBUG("Slice quotas/used RBGs: " << [&] {
        std::ostringstream os;
        for (size_t s = 0; s < m_quotas.size(); ++s)
        {
            os << m_quotas[s] << "/" << used[s] << " ";
        }
        return os.str();
    }());
    m_sliceAllocationTrace(Simulator::Now(), m_quotas, used);
    return symPerBeam;
}

namespace
{
/// Re-queue the feedback of a retransmission that could not be placed in this slot
void
BufferDlHarqFeedback(const std::vector<DlHarqInfo>& dlHarqFeedback,
                     std::vector<DlHarqInfo>* dlHarqToRetransmit,
                     uint16_t rnti,
                     uint8_t harqProcess)
{
    for (const auto& feedback : dlHarqFeedback)
    {
        if (feedback.m_rnti == rnti && feedback.m_harqProcessId == harqProcess)
        {
            dlHarqToRetransmit->push_back(feedback);
            return;
        }
    }
    NS_ABORT_MSG("No HARQ feedback for RNTI " << rnti << " process " << +harqProcess);
}
} // namespace

uint8_t
NrMacSchedulerOfdmaSlicedPf::ScheduleDlHarq(PointInFTPlane* startingPoint,
                                            uint8_t symAvail,
                                            const ActiveHarqMap& activeDlHarq,
                                            const std::unordered_map<uint16_t, UePtr>& ueMap,
                                            std::vector<DlHarqInfo>* dlHarqToRetransmit,
                                            const std::vector<DlHarqInfo>& dlHarqFeedback,
                                            SlotAllocInfo* slotAlloc) const
{
    NS_LOG_FUNCTION(this << +symAvail);

    // Fall back to the 5G-LENA behaviour when disabled, without quotas, or when a UE has no
    // slice yet (signalling before the slice mapping)
    bool inBlock = m_sliceHarqRetx && !m_quotas.empty();
    for (const auto& [beamId, harqs] : activeDlHarq)
    {
        for (const auto& it : harqs)
        {
            inBlock = inBlock && m_ueSlice.contains(it->second.m_dciElement->m_rnti);
        }
    }
    if (!inBlock)
    {
        return NrMacSchedulerOfdmaPF::ScheduleDlHarq(startingPoint,
                                                     symAvail,
                                                     activeDlHarq,
                                                     ueMap,
                                                     dlHarqToRetransmit,
                                                     dlHarqFeedback,
                                                     slotAlloc);
    }
    NS_ABORT_MSG_IF(activeDlHarq.size() > 1,
                    "Slicing needs all UEs on a single gNB beam, but there are "
                        << activeDlHarq.size() << " beams with DL HARQ retransmissions");

    const uint32_t numRbg = GetBandwidthInRbg();
    const std::vector<bool> availableRbgs = GetDlBitmask();
    std::vector<uint32_t> blockStart(m_quotas.size() + 1, 0);
    std::partial_sum(m_quotas.begin(), m_quotas.end(), blockStart.begin() + 1);
    const uint32_t totalQuota = blockStart.back();

    m_retxTime = Simulator::Now();
    m_retxRbgs.assign(numRbg, false);
    m_retxUsed.assign(m_quotas.size(), 0);
    m_retxSlotAlloc = slotAlloc;
    m_retxSym = 0;

    std::set<uint16_t> allocatedUe;
    uint8_t span = 0;
    for (const auto& [beamId, harqs] : activeDlHarq)
    {
        for (const auto& it : harqs)
        {
            HarqProcess& process = it->second;
            NS_ASSERT_MSG(process.m_status == HarqProcess::RECEIVED_FEEDBACK,
                          "Process " << +it->first << " is not in RECEIVED_FEEDBACK status");
            process.m_status = HarqProcess::WAITING_FEEDBACK;
            process.m_timer = 0;
            const auto old = process.m_dciElement;
            NS_ASSERT(old->m_format == DciInfoElementTdma::DL);
            const uint16_t rnti = old->m_rnti;

            // One retransmission per UE and slot; it must fit in the data symbols
            if (allocatedUe.contains(rnti) || old->m_numSym > symAvail)
            {
                BufferDlHarqFeedback(dlHarqFeedback, dlHarqToRetransmit, rnti, old->m_harqProcess);
                continue;
            }

            const uint8_t slice = m_ueSlice.at(rnti);
            const uint32_t begin = blockStart[slice];
            const uint32_t end = blockStart[slice + 1];
            auto isFree = [&](uint32_t rbg) { return availableRbgs[rbg] && !m_retxRbgs[rbg]; };
            const auto needed = static_cast<uint32_t>(
                std::count(old->m_rbgBitmask.begin(), old->m_rbgBitmask.end(), true));

            // Keep the original RBGs if they are all free and inside the block; otherwise take
            // the lowest free RBGs of the block, then RBGs that belong to no block
            std::vector<bool> mask(numRbg, false);
            bool keep = old->m_rbgBitmask.size() == numRbg;
            for (uint32_t rbg = 0; keep && rbg < numRbg; ++rbg)
            {
                keep = !old->m_rbgBitmask[rbg] || (rbg >= begin && rbg < end && isFree(rbg));
            }
            uint32_t picked = 0;
            if (keep)
            {
                mask = old->m_rbgBitmask;
                picked = needed;
            }
            else
            {
                for (uint32_t rbg = begin; rbg < end && picked < needed; ++rbg)
                {
                    if (isFree(rbg))
                    {
                        mask[rbg] = true;
                        ++picked;
                    }
                }
                for (uint32_t rbg = totalQuota; rbg < numRbg && picked < needed; ++rbg)
                {
                    if (isFree(rbg))
                    {
                        mask[rbg] = true;
                        ++picked;
                    }
                }
            }
            if (picked < needed)
            {
                NS_LOG_INFO("No room in the block of slice " << +slice << " for the retx of UE "
                                                             << rnti << ", buffered");
                BufferDlHarqFeedback(dlHarqFeedback, dlHarqToRetransmit, rnti, old->m_harqProcess);
                continue;
            }

            auto dci = std::make_shared<DciInfoElementTdma>(rnti,
                                                            old->m_format,
                                                            startingPoint->m_sym,
                                                            old->m_numSym,
                                                            old->m_mcs,
                                                            old->m_rank,
                                                            old->m_precMats,
                                                            old->m_tbSize,
                                                            0,
                                                            old->m_rv + 1,
                                                            DciInfoElementTdma::DATA,
                                                            old->m_bwpIndex,
                                                            old->m_tpc);
            dci->m_rbgBitmask = mask;
            dci->m_harqProcess = old->m_harqProcess;
            process.m_dciElement = dci;

            VarTtiAllocInfo slotInfo(dci);
            for (const auto& rlcPdu : process.m_rlcPduInfo)
            {
                slotInfo.m_rlcPduInfo.push_back(rlcPdu);
            }
            slotAlloc->m_varTtiAllocInfo.push_back(slotInfo);
            ueMap.at(rnti)->m_dlMRBRetx = dci->m_numSym * needed;

            for (uint32_t rbg = 0; rbg < numRbg; ++rbg)
            {
                if (mask[rbg])
                {
                    m_retxRbgs[rbg] = true;
                }
            }
            m_retxUsed[slice] += needed;
            allocatedUe.insert(rnti);
            span = std::max(span, dci->m_numSym);
            NS_LOG_DEBUG("UE " << rnti << " slice " << +slice << " RETX harqId "
                               << +dci->m_harqProcess << " rv " << +dci->m_rv << " on " << needed
                               << " RBGs, symbols " << +dci->m_symStart << "-"
                               << dci->m_symStart + dci->m_numSym - 1);
        }
    }

    // New data starts on the same symbols, so the slot symbol budget is not reduced. The retx
    // symbols are counted here in case no new data follows; CreateDlDci removes them again
    // when a new-data DCI (which spans them) is created.
    if (span > 0)
    {
        slotAlloc->m_numSymAlloc += span;
        m_retxSym = span;
    }
    return 0;
}

std::shared_ptr<DciInfoElementTdma>
NrMacSchedulerOfdmaSlicedPf::CreateDlDci(PointInFTPlane* spoint,
                                         const std::shared_ptr<NrMacSchedulerUeInfo>& ueInfo,
                                         uint32_t maxSym) const
{
    auto dci = NrMacSchedulerOfdmaPF::CreateDlDci(spoint, ueInfo, maxSym);
    if (dci && m_retxSym > 0 && m_retxTime == Simulator::Now())
    {
        NS_ASSERT_MSG(dci->m_numSym >= m_retxSym &&
                          m_retxSlotAlloc->m_numSymAlloc >= m_retxSym,
                      "New data does not cover the symbols of the in-block retransmissions");
        m_retxSlotAlloc->m_numSymAlloc -= m_retxSym;
        m_retxSym = 0;
    }
    return dci;
}

} // namespace ns3
