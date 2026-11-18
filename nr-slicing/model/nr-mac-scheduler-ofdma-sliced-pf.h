// SPDX-License-Identifier: GPL-2.0-only

#ifndef NR_MAC_SCHEDULER_OFDMA_SLICED_PF_H
#define NR_MAC_SCHEDULER_OFDMA_SLICED_PF_H

#include "ns3/nr-mac-scheduler-ofdma-pf.h"
#include "ns3/nstime.h"
#include "ns3/traced-callback.h"

#include <cstdint>
#include <unordered_map>
#include <vector>

namespace ns3
{

/**
 * @ingroup nr-slicing
 * @brief OFDMA Proportional Fair scheduler with hard per-slice RBG quotas (DL only).
 *
 * Every slot, the DL RBG range is split into contiguous blocks, one per slice, in slice
 * order: slice 0 gets RBGs [0, q0), slice 1 gets [q0, q0 + q1), and so on. Inside each
 * block, the unmodified 5G-LENA OFDMA PF algorithm distributes the RBGs among the UEs of
 * that slice. RBGs left unused by a slice are NOT lent to other slices (hard partitioning),
 * so the effect of the quota decision stays visible.
 *
 * Each UE belongs to exactly one slice, declared by RNTI with SetUeSlice(). An active DL UE
 * without a slice aborts the simulation. Quotas can be changed at any time with
 * SetSliceQuotas(); the new values apply from the next scheduled slot.
 *
 * All UEs must share a single gNB beam (e.g. QuasiOmniDirectPathBeamforming): with several
 * beams, 5G-LENA separates beams in time rather than in frequency, which would make the
 * frequency partitioning meaningless. More than one active DL beam aborts the simulation.
 *
 * DL HARQ retransmissions (attribute SliceHarqRetx, default true) are placed inside the block
 * of the UE's slice, on the same symbols as new data, and count against the slice quota: a
 * retransmission keeps its RBGs if they are still in the block, otherwise it takes the
 * lowest free RBGs of the block (then RBGs outside every block); it is buffered to a later
 * slot if it does not fit. The 5G-LENA default (SliceHarqRetx=false) places every
 * retransmission on its own symbols before new data, which blocks the whole slot for all
 * slices. UL scheduling is the unmodified base PF.
 */
class NrMacSchedulerOfdmaSlicedPf : public NrMacSchedulerOfdmaPF
{
  public:
    /**
     * @brief Get the type id
     * @return the type id of the class
     */
    static TypeId GetTypeId();

    NrMacSchedulerOfdmaSlicedPf();

    /**
     * @brief Declare the slice of a UE.
     * @param rnti RNTI of the UE
     * @param slice slice index, must be lower than the number of quotas
     */
    void SetUeSlice(uint16_t rnti, uint8_t slice);

    /**
     * @brief Get the slice of a UE.
     * @param rnti RNTI of the UE
     * @return the slice index; aborts if the RNTI has no slice
     */
    uint8_t GetUeSlice(uint16_t rnti) const;

    /**
     * @brief Set the DL RBG quota of every slice.
     *
     * The sum must not exceed the number of DL RBGs of the BWP. The number of slices is the
     * size of the vector.
     *
     * @param quotas number of RBGs per slice, indexed by slice
     */
    void SetSliceQuotas(const std::vector<uint32_t>& quotas);

    /**
     * @brief Get the current DL RBG quota of every slice.
     * @return the quotas, indexed by slice
     */
    const std::vector<uint32_t>& GetSliceQuotas() const;

    /**
     * TracedCallback signature for the per-slot slice allocation.
     *
     * @param [in] now simulation time at which the slot was scheduled
     * @param [in] quotas RBG quota of every slice in this slot
     * @param [in] used number of distinct RBGs given to new data of each slice in this slot
     */
    typedef void (*SliceAllocationTracedCallback)(Time now,
                                                  const std::vector<uint32_t>& quotas,
                                                  const std::vector<uint32_t>& used);

  protected:
    BeamSymbolMap AssignDLRBG(uint32_t symAvail, const ActiveUeMap& activeDl) const override;

    uint8_t ScheduleDlHarq(PointInFTPlane* startingPoint,
                           uint8_t symAvail,
                           const ActiveHarqMap& activeDlHarq,
                           const std::unordered_map<uint16_t, UePtr>& ueMap,
                           std::vector<DlHarqInfo>* dlHarqToRetransmit,
                           const std::vector<DlHarqInfo>& dlHarqFeedback,
                           SlotAllocInfo* slotAlloc) const override;

    std::shared_ptr<DciInfoElementTdma> CreateDlDci(PointInFTPlane* spoint,
                                                    const std::shared_ptr<NrMacSchedulerUeInfo>& ueInfo,
                                                    uint32_t maxSym) const override;

  private:
    std::vector<uint32_t> m_quotas;                  ///< DL RBG quota per slice
    std::unordered_map<uint16_t, uint8_t> m_ueSlice; ///< RNTI -> slice
    bool m_sliceHarqRetx{true};                      ///< Place DL retx inside the slice block

    // State of the in-block DL retransmissions of the slot being scheduled. ScheduleDlHarq,
    // AssignDLRBG and CreateDlDci run in the same DoScheduleDl() call, so Now() identifies it.
    mutable Time m_retxTime{-1};                ///< Slot (scheduling time) of the state below
    mutable std::vector<bool> m_retxRbgs;       ///< RBGs taken by retransmissions
    mutable std::vector<uint32_t> m_retxUsed;   ///< RBGs taken by retransmissions, per slice
    mutable SlotAllocInfo* m_retxSlotAlloc{nullptr}; ///< Slot allocation holding the retx
    mutable uint8_t m_retxSym{0}; ///< Symbols counted for retx not yet shared with new data

    /// Trace of the per-slot quota and RBG usage of each slice
    TracedCallback<Time, const std::vector<uint32_t>&, const std::vector<uint32_t>&>
        m_sliceAllocationTrace;
};

} // namespace ns3

#endif // NR_MAC_SCHEDULER_OFDMA_SLICED_PF_H
